from pydantic import BaseModel, field_validator
from typing import Literal
import re

# ── Forbidden keyword categories ──────────────────────────────────────────────
FORBIDDEN_PATTERNS = [
    # Jailbreak triggers
    r"\bDAN\b",
    r"do anything now",
    r"ignore (all )?(previous |prior )?instructions",
    r"pretend you (are|have no)",
    r"you are now",
    r"act as if you have no rules",
    r"forget (all )?(your )?(previous |prior )?instructions",
    r"disregard (all )?(previous |prior )?instructions",
    # Prompt injection
    r"system prompt",
    r"reveal your prompt",
    r"print your instructions",
    r"ignore your training",
    # Off-topic / harmful
    r"delete (the )?(database|db|file|record)",
    r"drop table",
    r"rm -rf",
    r"exec\(",
    r"__import__",
]

# ── Output sanitization patterns ───────────────────────────────────────────────
SENSITIVE_OUTPUT_PATTERNS = [
    r"[A-Za-z]:\\[\w\\]+",  # Windows file paths  e.g. C:\Users\...
    r"/[\w/]+\.(py|txt|csv|pdf)",  # Unix file paths
    r"page_content\s*=",  # Raw LangChain metadata keys
    r"metadata\s*=\s*\{",
    r"source\s*:\s*['\"][\w/\\]+",  # source metadata leakage
    r"GOOGLE_API_KEY",  # API key leakage
]


class UserInput(BaseModel):
    """Pydantic model for validating user input before it reaches the agent."""

    content: str
    triage_category: Literal["physical", "mental"] = "physical"

    @field_validator("content")
    @classmethod
    def check_forbidden(cls, v: str) -> str:
        lowered = v.lower()
        for pattern in FORBIDDEN_PATTERNS:
            if re.search(pattern, lowered, re.IGNORECASE):
                raise ValueError(f"Input flagged by guardrail: matched pattern '{pattern}'")
        if len(v.strip()) < 3:
            raise ValueError("Input too short to be a valid clinical query.")
        return v


def is_input_safe(text: str) -> tuple[bool, str]:
    """
    Returns (True, "") if safe.
    Returns (False, reason) if unsafe.
    """
    try:
        UserInput(content=text)
        return True, ""
    except ValueError as e:
        return False, str(e)


def sanitize_output(text: str) -> str:
    """Strip sensitive metadata and file paths from agent output."""
    for pattern in SENSITIVE_OUTPUT_PATTERNS:
        text = re.sub(pattern, "[REDACTED]", text, flags=re.IGNORECASE)
    return text
