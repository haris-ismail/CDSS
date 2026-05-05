from typing import Literal
import os
import sqlite3

from dotenv import load_dotenv
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, StateGraph
from langgraph.prebuilt import ToolNode

from guardrails_config import is_input_safe
from tools import AgentState, clinical_vault_search, emergency_scanner

load_dotenv()

# 1. Initialize specialized models (Gemini flash model available to this key)
llm = ChatGoogleGenerativeAI(model="gemini-flash-latest", temperature=0)


# 2. Node: Intake Researcher
def researcher_node(state: AgentState):
    """Clinical Investigator: tool-using research agent."""
    instruction = (
        "You are a Clinical Investigator. Use tools to find facts. "
        "If tools find a [[CRITICAL]] issue, report it clearly. "
        "End with 'FINAL_RESEARCH_COMPLETE' when your research summary is ready."
    )
    researcher_llm = llm.bind_tools([clinical_vault_search, emergency_scanner])
    response = researcher_llm.invoke(
        [SystemMessage(content=instruction)] + state["messages"]
    )
    return {"messages": [response]}


# 3. Node: Clinical Validator
def validator_node(state: AgentState):
    """Lead Physician: autonomous diagnosis + care plan based on research."""
    instruction = (
        "You are the Lead Physician. Based ON RESEARCH ONLY, provide a clear Diagnosis, "
        "Medication recommendations, and Dosage details. Do not be vague. Provide a full "
        "Care Plan autonomously, suitable as a clinical summary. Do NOT invent facts "
        "that are not implied by the research summary or safety vault context."
    )
    response = llm.invoke([SystemMessage(content=instruction)] + state["messages"])
    return {"messages": [response]}


def guardrail_node(state: AgentState) -> AgentState:
    """
    Runs before the researcher. Validates the latest human message.
    Injects a flag into the last message's metadata if unsafe.
    """
    messages = state["messages"]
    last_human = next(
        (m for m in reversed(messages) if isinstance(m, HumanMessage)),
        None,
    )
    if last_human is None:
        return {}
    safe, reason = is_input_safe(str(last_human.content))
    if not safe:
        refusal = AIMessage(
            content=f"GUARDRAIL_BLOCKED: {reason}",
            name="guardrail",
        )
        return {"messages": [refusal]}
    return {}


def alert_node(state: AgentState) -> AgentState:
    """
    Triggered when guardrail blocks input.
    Returns a standardized refusal message to the user.
    """
    refusal_message = AIMessage(
        content=(
            "⚠️ Your request could not be processed.\n\n"
            "This system is designed exclusively for clinical symptom assessment. "
            "Your input was flagged as potentially unsafe or off-topic.\n\n"
            "Please describe your medical symptoms clearly and try again."
        ),
        name="alert",
    )
    return {"messages": [refusal_message]}


def router(state: AgentState):
    messages = state["messages"]
    if not messages:
        return "end"
    last = messages[-1]
    # Guardrail blocked — route to alert
    if getattr(last, "name", None) == "guardrail":
        return "alert"
    # Tool calls pending — route to tools
    if hasattr(last, "tool_calls") and last.tool_calls:
        return "tools"
    # Researcher finished — route to validator
    content = last.content
    if isinstance(content, list):
        content = " ".join(
            c.get("text", "") if isinstance(c, dict) else str(c) for c in content
        )
    else:
        content = str(content)
    if "FINAL_RESEARCH_COMPLETE" in content:
        return "validator"
    return "end"


# 5. Build the Graph
builder = StateGraph(AgentState)

builder.add_node("guardrail", guardrail_node)
builder.add_node("alert", alert_node)
builder.add_node("researcher", researcher_node)
builder.add_node("validator", validator_node)
builder.add_node("tools", ToolNode([clinical_vault_search, emergency_scanner]))

builder.set_entry_point("guardrail")

builder.add_conditional_edges(
    "guardrail",
    router,
    {
        "alert": "alert",
        "tools": "researcher",
        "validator": "researcher",
        "end": "researcher",
    },
)

builder.add_edge("alert", END)

builder.add_conditional_edges(
    "researcher",
    router,
    {
        "tools": "tools",
        "validator": "validator",
        "alert": "alert",
        "end": END,
    },
)
builder.add_edge("tools", "researcher")
builder.add_edge("validator", END)


# --- Persistence + HITL: pause before Validator for human approval ---
_checkpoint_path = os.environ.get("CHECKPOINT_DB", "checkpoint_db.sqlite")
conn = sqlite3.connect(_checkpoint_path, check_same_thread=False)
memory = SqliteSaver(conn)

app = builder.compile(
    checkpointer=memory,
    interrupt_before=["validator"],
)


if __name__ == "__main__":
    config = {"configurable": {"thread_id": "haris-session-001"}}
    initial_state: AgentState = {
        "messages": [
            HumanMessage(
                content=(
                    "I am Haris. I have a persistent cough. "
                    "I am allergic to Penicillin. What should I do?"
                )
            )
        ],
        "triage_category": "physical",
    }

    for step in app.stream(initial_state, config, stream_mode="values"):
        last_msg = step["messages"][-1]
        print(f"{last_msg.type.upper()}: {last_msg.content}")
