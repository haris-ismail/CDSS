"""
schema.py — Pydantic request/response contracts for Health-Core API
"""

from pydantic import BaseModel, Field
from typing import Optional, List
from enum import Enum


class TriageCategory(str, Enum):
    physical = "physical"
    mental   = "mental"


class ChatRequest(BaseModel):
    message: str = Field(
        ...,
        min_length=3,
        description="The patient's symptom description or clinical query.",
        example="I have a fever above 101°F and a persistent cough."
    )
    thread_id: str = Field(
        ...,
        description="Session identifier. Reuse the same ID to continue a conversation.",
        example="patient-session-001"
    )
    triage_category: TriageCategory = Field(
        default=TriageCategory.physical,
        description="Route the query to the physical or mental health domain."
    )


class ToolCall(BaseModel):
    name: str
    result_preview: str  # first 200 chars of the tool output


class ChatResponse(BaseModel):
    thread_id: str
    answer: str
    status: str          # "ok" | "guardrail_blocked" | "emergency" | "error"
    tools_used: List[str] = []
    tool_details: List[ToolCall] = []


class StreamChunk(BaseModel):
    """Shape of each SSE data payload on the /stream endpoint."""
    node: str            # which graph node produced this chunk
    content: str         # text content of the message
    done: bool = False   # True only on the final chunk
