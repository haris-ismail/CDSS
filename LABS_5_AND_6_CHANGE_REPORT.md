# Change Report — Lab 5 & Lab 6 (Health-Core CDSS)

This document summarizes capabilities and file-level changes associated with **Lab 5** (persistence and human-in-the-loop operation) and **Lab 6** (guardrails and output sanitization). Lab 5 items are inferred from the project structure and modules that predate the Lab 6 guardrail work; Lab 6 items reflect the guardrail implementation described in the Lab 6 guide.

---

## Lab 5 — Persistence & Human-in-the-Loop (HITL)

### Goals (as reflected in the codebase)

- **Conversation checkpointing** so sessions survive restarts and reuse a stable `thread_id`.
- **Human review before the Validator** so a clinician can approve, edit, or cancel the researcher’s output before the Lead Physician node runs.

### Primary artifacts

| Area | Location | What it does |
|------|-----------|----------------|
| **SQLite checkpointer** | `multi_agent_graph.py` | `SqliteSaver` over `checkpoint_db.sqlite`; compiled graph uses `checkpointer=memory`. |
| **Interrupt before Validator** | `multi_agent_graph.py` | `interrupt_before=["validator"]` pauses the graph after the researcher finishes and before `validator_node`. |
| **Interactive HITL CLI** | `approval_logic.py` | Streams a user turn, detects pause at Validator, offers proceed / edit researcher output / cancel, can call `app.update_state(..., as_node="researcher")` and resume with `app.stream(None, ...)`. |
| **Persistence demo** | `persistence_test.py` | Fixed `thread_id`, streams messages, **`auto_resume`** loops through Validator interrupts without prompts (useful for automated continuation), and demonstrates reloading prior messages after restart. |
| **Multi-agent graph** | `multi_agent_graph.py` | **Researcher** (tool-bound investigator) and **Validator** (lead physician) as separate nodes; **ToolNode** for `clinical_vault_search` and `emergency_scanner`; router switches among tools, validator, and end. |
| **Shared state & tools** | `tools.py` | `AgentState` with `messages` (`operator.add`) and `triage_category`; Chroma-backed vault tools. |
| **UI (streaming)** | `ui.py` | Streamlit chat calling `app.stream(...)` with `HumanMessage` input (runs full graph; subject to HITL/interrupt behavior depending on checkpoint state). |

### Legacy / alternate graph

- **`graph.py`** — Simpler LangGraph using **OpenAI** (`ChatOpenAI`) and a single model + tools pattern. The course project appears to standardize on **`multi_agent_graph.py`** with **Gemini** for the deployed CDSS flow.

### Lab 5–style outcomes

1. **Durability:** Thread state is recoverable via checkpoints.
2. **Safety governance:** Optional human gate before autonomous diagnosis/care-plan generation (Validator).
3. **Separation of duties:** Research (tools + summary) vs validation (clinical summary) in distinct nodes.

---

## Lab 6 — Guardrails & Output Sanitization

### Goals

- **Input guardrails** before any researcher work (regex + Pydantic validation).
- **User-facing refusal** when input is unsafe or off-topic.
- **Output sanitization** in the UI to reduce leakage of paths, metadata, and API key strings.

### New files

| File | Purpose |
|------|---------|
| `guardrails_config.py` | Forbidden input patterns, `UserInput` validation, `is_input_safe()`, `sanitize_output()` for sensitive output patterns. |
| `security_report.md` | Adversarial test log, architecture summary, limitations (matches Lab 6 security deliverable). |
| `test_sanitization.py` | Quick manual checks for `sanitize_output()` on sample strings. |

### Modified files

| File | Changes |
|------|---------|
| `multi_agent_graph.py` | Import `is_input_safe`. Added **`guardrail_node`** (validates latest human message; on failure appends `AIMessage` with `name="guardrail"`). Added **`alert_node`** (standard refusal `AIMessage` with `name="alert"`). Replaced narrow router with version that routes **`guardrail` → alert**, tool calls → tools, **`FINAL_RESEARCH_COMPLETE` → validator**, else end. **Entry point** is **`guardrail`** (not researcher). New edges: `guardrail` → conditional → `alert` or `researcher`; `alert` → `END`; researcher routing includes **`alert`** branch. Checkpoint + **`interrupt_before=["validator"]`** unchanged. |
| `ui.py` | Import **`sanitize_output`**. **`_extract_text`** normalizes list/string content and returns **`sanitize_output(text)`** so displayed assistant output is redacted. |

### Behavioral summary

- **Safe clinical input:** `guardrail` → `researcher` → (tools loop) → pause before `validator` if HITL enabled → `validator` → `END`.
- **Blocked input:** `guardrail` → `alert` → `END` (researcher never runs).
- **UI:** All extracted assistant text passes through **`sanitize_output`** before markdown display.

### Implementation note

- Guardrail and alert nodes return **`{"messages": [single_new_message]}`** so appends align with **`AgentState`** message reducer (`operator.add`). Replacing the entire message list in an update would duplicate history.

### How to verify

```bash
python test_sanitization.py
python -m streamlit run ui.py
```

Optional: run `approval_logic.py` or `persistence_test.py` with safe vs adversarial prompts to compare blocked vs full pipeline behavior.

---

## Quick reference — files touched for Lab 6 only

- **Added:** `guardrails_config.py`, `security_report.md`, `test_sanitization.py`
- **Updated:** `multi_agent_graph.py`, `ui.py`

---

## Limitations of this report

- There is **no git history** in the workspace snapshot used to generate this report, so Lab 5 cannot be described as a line-by-line diff from a prior commit.
- **Lab 5** is described from **existing modules** (`checkpoint_db.sqlite`, `approval_logic.py`, `persistence_test.py`, compiled graph options). **Lab 6** is described from the **guardrail implementation** above.

If your course defines Lab 5 or Lab 6 differently, map this report’s sections to your rubric and adjust filenames or bullet points as needed.
