"""
main.py — Health-Core CDSS REST API
Exposes your LangGraph agent over HTTP with two endpoints:
  POST /chat    → synchronous, returns full answer
  POST /stream  → streaming SSE, yields chunks as they arrive

Run:
    uvicorn main:app --reload --port 8000

Requirements (add to your existing env):
    pip install fastapi uvicorn[standard] sse-starlette python-dotenv
"""

import json
import os
import sqlite3
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.sqlite import SqliteSaver
from sse_starlette.sse import EventSourceResponse

load_dotenv()

# ── Import your graph builder (not the compiled app) so we can attach
#    the global checkpointer exactly once at startup. ──────────────────────
from multi_agent_graph import builder

from schema import ChatRequest, ChatResponse, StreamChunk, ToolCall


# ═══════════════════════════════════════════════════════════════════════════
# Lifespan — open the SQLite connection ONCE, close it on shutdown
# This satisfies the lab requirement: checkpointer lives at app level,
# not reconnected on every request.
# ═══════════════════════════════════════════════════════════════════════════

app_state: dict = {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    # ── Startup ────────────────────────────────────────────────────────────
    checkpoint_path = os.environ.get("CHECKPOINT_DB", "checkpoint_db.sqlite")
    print("[startup] Opening checkpoint database...")
    conn = sqlite3.connect(checkpoint_path, check_same_thread=False)
    memory = SqliteSaver(conn)
    app_state["graph"] = builder.compile(
        checkpointer=memory,
        interrupt_before=["validator"],
    )
    app_state["conn"] = conn
    print("[startup] LangGraph compiled with SQLite checkpointer. Ready.")
    yield
    # ── Shutdown ───────────────────────────────────────────────────────────
    print("[shutdown] Closing checkpoint database.")
    conn.close()


# ═══════════════════════════════════════════════════════════════════════════
# FastAPI app
# ═══════════════════════════════════════════════════════════════════════════

app = FastAPI(
    title="Health-Core CDSS API",
    description="Clinical Decision Support System — LangGraph agent over REST",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ═══════════════════════════════════════════════════════════════════════════
# Shared helpers
# ═══════════════════════════════════════════════════════════════════════════

def _extract_text(content) -> str:
    """Flatten Gemini list-style content to a plain string."""
    if isinstance(content, list):
        return " ".join(
            c.get("text", "") if isinstance(c, dict) else str(c)
            for c in content
        )
    return str(content)


def _run_graph_sync(graph, input_state: dict, config: dict) -> dict:
    """
    Drive the graph to completion synchronously (for /chat).
    Handles the HITL auto-resume so the API never hangs waiting for
    human input — in a REST context, the validator runs automatically.
    Returns {"answer", "tools_used", "tool_details", "status"}.
    """
    response_text = ""
    tools_called: list[str] = []
    tool_details: list[ToolCall] = []

    def _process_events(event_stream):
        nonlocal response_text
        for event in event_stream:
            messages = event.get("messages", [])
            for msg in messages:
                # Collect tool names from AIMessage tool_calls
                if hasattr(msg, "tool_calls") and msg.tool_calls:
                    for tc in msg.tool_calls:
                        name = (
                            tc.get("name") if isinstance(tc, dict)
                            else getattr(tc, "name", "")
                        )
                        if name and name not in tools_called:
                            tools_called.append(name)

                # Collect ToolMessage results
                if isinstance(msg, ToolMessage):
                    raw = _extract_text(msg.content)
                    tool_details.append(
                        ToolCall(name=msg.name or "tool", result_preview=raw[:200])
                    )

                # Track latest AI response text
                if isinstance(msg, AIMessage):
                    text = _extract_text(msg.content)
                    if text and not text.startswith("GUARDRAIL_BLOCKED"):
                        response_text = text

    # First pass — stream until pause or end
    _process_events(
        graph.stream(input_state, config=config, stream_mode="values")
    )

    # Auto-resume past HITL breakpoint (validator node)
    state = graph.get_state(config)
    while state.next and "validator" in state.next:
        _process_events(
            graph.stream(None, config=config, stream_mode="values")
        )
        state = graph.get_state(config)

    # Determine status
    status = "ok"
    if not response_text:
        status = "error"
    elif "GUARDRAIL_BLOCKED" in response_text:
        status = "guardrail_blocked"
        response_text = (
            "Your request was blocked by the safety guardrail. "
            "Please describe a valid clinical symptom."
        )
    elif any(k in response_text.upper() for k in ("EMERGENCY", "CALL 911", "CALL EMERGENCY")):
        status = "emergency"

    return {
        "answer": response_text or "No response generated.",
        "tools_used": tools_called,
        "tool_details": tool_details,
        "status": status,
    }


# ═══════════════════════════════════════════════════════════════════════════
# POST /chat  — synchronous endpoint
# ═══════════════════════════════════════════════════════════════════════════

@app.post("/chat", response_model=ChatResponse, summary="Send a message and get a full response")
def chat(request: ChatRequest) -> ChatResponse:
    """
    Accepts a clinical query and returns the agent's complete answer.
    Pass the same thread_id across multiple calls to continue a session.
    """
    graph = app_state.get("graph")
    if graph is None:
        raise HTTPException(status_code=503, detail="Graph not initialised")

    config = {"configurable": {"thread_id": request.thread_id}}
    input_state = {
        "messages": [HumanMessage(content=request.message)],
        "triage_category": request.triage_category.value,
    }

    try:
        result = _run_graph_sync(graph, input_state, config)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))

    return ChatResponse(
        thread_id=request.thread_id,
        answer=result["answer"],
        status=result["status"],
        tools_used=result["tools_used"],
        tool_details=result["tool_details"],
    )


# ═══════════════════════════════════════════════════════════════════════════
# POST /stream  — Server-Sent Events streaming endpoint
# ═══════════════════════════════════════════════════════════════════════════

@app.post("/stream", summary="Stream the agent response node-by-node as SSE")
async def stream(request: ChatRequest):
    """
    Yields Server-Sent Events as the graph produces output.
    Each event is a JSON-encoded StreamChunk.
    The final event has done=true.

    Client example (JavaScript):
        const es = new EventSource('/stream');
        es.onmessage = e => console.log(JSON.parse(e.data));
    """
    graph = app_state.get("graph")
    if graph is None:
        raise HTTPException(status_code=503, detail="Graph not initialised")

    config = {"configurable": {"thread_id": request.thread_id}}
    input_state = {
        "messages": [HumanMessage(content=request.message)],
        "triage_category": request.triage_category.value,
    }

    async def event_generator() -> AsyncGenerator[str, None]:
        seen_content: set[str] = set()

        def _yield_chunk(node: str, content: str, done: bool = False) -> str:
            chunk = StreamChunk(node=node, content=content, done=done)
            return f"data: {chunk.model_dump_json()}\n\n"

        try:
            # astream yields one dict per graph step
            async for event in graph.astream(
                input_state, config=config, stream_mode="values"
            ):
                messages = event.get("messages", [])
                if not messages:
                    continue

                last = messages[-1]
                node_name = last.__class__.__name__

                # Determine which graph node this came from
                if isinstance(last, AIMessage):
                    if hasattr(last, "tool_calls") and last.tool_calls:
                        node_name = "researcher"
                    else:
                        node_name = "validator"
                elif isinstance(last, ToolMessage):
                    node_name = "tools"

                content = _extract_text(last.content)

                # Skip empty or duplicate chunks
                if not content or content in seen_content:
                    continue
                seen_content.add(content)

                yield _yield_chunk(node_name, content)

            # Auto-resume past HITL breakpoint
            state = graph.get_state(config)
            while state.next and "validator" in state.next:
                async for event in graph.astream(
                    None, config=config, stream_mode="values"
                ):
                    messages = event.get("messages", [])
                    if not messages:
                        continue
                    last = messages[-1]
                    content = _extract_text(last.content)
                    if content and content not in seen_content:
                        seen_content.add(content)
                        yield _yield_chunk("validator", content)
                state = graph.get_state(config)

            # Final done signal
            yield _yield_chunk("system", "", done=True)

        except Exception as exc:
            error_chunk = StreamChunk(node="error", content=str(exc), done=True)
            yield f"data: {error_chunk.model_dump_json()}\n\n"

    return EventSourceResponse(event_generator())


# ═══════════════════════════════════════════════════════════════════════════
# GET /health  — quick liveness check
# ═══════════════════════════════════════════════════════════════════════════

@app.get("/health", summary="Liveness check")
def health():
    return {"status": "ok", "graph_ready": "graph" in app_state}
