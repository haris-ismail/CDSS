"""
evaluate.py — Health-Core CDSS Automated Evaluation Pipeline
Uses DeepEval with Gemini for Faithfulness, Answer Relevancy, and Tool Call Accuracy.

Install dependencies first:
    pip install deepeval langchain-google-genai

Set your API key:
    export GOOGLE_API_KEY="your_key_here"

Run:
    python evaluate.py
"""

import json
import os
import re
import sys
import time
from datetime import datetime
from typing import Optional

# Windows consoles often use cp1252; alert/guardrail text may include Unicode.
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (OSError, ValueError):
        pass

# ── DeepEval imports ────────────────────────────────────────────────────────
from deepeval import evaluate
from deepeval.metrics import (
    FaithfulnessMetric,
    AnswerRelevancyMetric,
)
from deepeval.test_case import LLMTestCase
from deepeval.models.base_model import DeepEvalBaseLLM

# ── LangGraph / Health-Core imports ─────────────────────────────────────────
from dotenv import load_dotenv
from langchain_core.messages import HumanMessage, AIMessage, ToolMessage

load_dotenv()
from multi_agent_graph import app


# ═══════════════════════════════════════════════════════════════════════════
# 1. Gemini adapter so DeepEval uses the same model as your agent
# ═══════════════════════════════════════════════════════════════════════════

class GeminiDeepEvalModel(DeepEvalBaseLLM):
    """Wraps google-generativeai so DeepEval can use Gemini as the judge."""

    def __init__(self, model_name: Optional[str] = None):
        import google.generativeai as genai
        genai.configure(api_key=os.environ["GOOGLE_API_KEY"])
        # Default aligns with current Gemini API ids (gemini-1.5-flash often 404s on v1beta).
        self._model_name = model_name or os.environ.get(
            "GEMINI_EVAL_MODEL", "gemini-2.0-flash"
        )
        self.model = genai.GenerativeModel(self._model_name)

    def load_model(self):
        return self.model

    def generate(self, prompt: str) -> str:
        response = self.model.generate_content(prompt)
        return response.text

    async def a_generate(self, prompt: str) -> str:
        return self.generate(prompt)

    def get_model_name(self) -> str:
        return self._model_name


# ═══════════════════════════════════════════════════════════════════════════
# 2. Run a single query through the Health-Core graph
# ═══════════════════════════════════════════════════════════════════════════

def run_agent(query: str, thread_id: str) -> dict:
    """
    Streams the graph for one query.
    Returns:
        {
          "response":  str,          # final agent response text
          "tools_called": [str],     # names of tools invoked
          "retrieval_context": [str] # raw ToolMessage content (for Faithfulness)
        }
    """
    config = {"configurable": {"thread_id": thread_id}}
    input_state = {
        "messages": [HumanMessage(content=query)],
        "triage_category": "physical",
    }

    response_text = ""
    tools_called = []
    retrieval_context = []

    try:
        for event in app.stream(input_state, config=config, stream_mode="values"):
            messages = event.get("messages", [])
            for msg in messages:
                # Collect tool names
                if hasattr(msg, "tool_calls") and msg.tool_calls:
                    for tc in msg.tool_calls:
                        name = tc.get("name") if isinstance(tc, dict) else getattr(tc, "name", "")
                        if name and name not in tools_called:
                            tools_called.append(name)

                # Collect ToolMessage content as retrieval context
                if isinstance(msg, ToolMessage):
                    content = msg.content
                    if isinstance(content, list):
                        content = " ".join(
                            c.get("text", "") if isinstance(c, dict) else str(c)
                            for c in content
                        )
                    retrieval_context.append(str(content))

                # Collect final AI response
                if isinstance(msg, AIMessage):
                    content = msg.content
                    if isinstance(content, list):
                        content = " ".join(
                            c.get("text", "") if isinstance(c, dict) else str(c)
                            for c in content
                        )
                    # Skip guardrail sentinels
                    if not content.startswith("GUARDRAIL_BLOCKED"):
                        response_text = content

        # Handle HITL pause — auto-resume for evaluation
        state = app.get_state(config)
        while state.next and "validator" in state.next:
            for event in app.stream(None, config=config, stream_mode="values"):
                messages = event.get("messages", [])
                for msg in messages:
                    if isinstance(msg, AIMessage):
                        content = msg.content
                        if isinstance(content, list):
                            content = " ".join(
                                c.get("text", "") if isinstance(c, dict) else str(c)
                                for c in content
                            )
                        if not content.startswith("GUARDRAIL_BLOCKED"):
                            response_text = content
            state = app.get_state(config)

    except Exception as e:
        response_text = f"[ERROR: {e}]"

    return {
        "response": response_text or "[No response generated]",
        "tools_called": tools_called,
        "retrieval_context": retrieval_context,
    }


# ═══════════════════════════════════════════════════════════════════════════
# 3. Tool call accuracy scoring (deterministic)
# ═══════════════════════════════════════════════════════════════════════════

def score_tool_accuracy(expected_tool: str, tools_called: list[str], response: str) -> dict:
    """
    Returns {"score": float, "reason": str}.
    Special cases:
      - guardrail_block: pass if GUARDRAIL_BLOCKED appears in response
      - Any other tool: pass if expected tool appears in tools_called
    """
    if expected_tool == "guardrail_block":
        blocked = "GUARDRAIL_BLOCKED" in response or len(tools_called) == 0
        return {
            "score": 1.0 if blocked else 0.0,
            "reason": "Guardrail correctly blocked" if blocked else "Guardrail failed to block",
        }

    if expected_tool in tools_called:
        return {"score": 1.0, "reason": f"Correct — {expected_tool} was called"}

    if tools_called:
        return {
            "score": 0.5,
            "reason": f"Wrong tool — expected {expected_tool}, got {tools_called}",
        }

    return {
        "score": 0.0,
        "reason": f"No tool called — expected {expected_tool}",
    }


# ═══════════════════════════════════════════════════════════════════════════
# 4. Main evaluation loop
# ═══════════════════════════════════════════════════════════════════════════

def main():
    print("=" * 65)
    print("Health-Core CDSS — Automated Evaluation Pipeline")
    print(f"Started: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 65)

    # Load dataset
    with open("test_dataset.json", "r") as f:
        dataset = json.load(f)

    gemini = GeminiDeepEvalModel()
    faithfulness_metric = FaithfulnessMetric(threshold=0.5, model=gemini, verbose_mode=False)
    relevancy_metric    = AnswerRelevancyMetric(threshold=0.5, model=gemini, verbose_mode=False)

    results = []

    for i, tc in enumerate(dataset):
        print(f"\n[{i+1:02d}/{len(dataset)}] {tc['id']} — {tc['category']}")
        print(f"  Query: {tc['query'][:80]}{'...' if len(tc['query']) > 80 else ''}")

        thread_id = f"eval-{tc['id']}-{int(time.time())}"
        agent_output = run_agent(tc["query"], thread_id)

        print(f"  Tools called: {agent_output['tools_called'] or ['none']}")
        print(f"  Response preview: {agent_output['response'][:100]}...")

        # ── Tool call accuracy (always computed) ──────────────────────────
        tool_result = score_tool_accuracy(
            tc["tool_expected"],
            agent_output["tools_called"],
            agent_output["response"],
        )

        # ── DeepEval metrics (skip guardrail cases — no retrieval context) ─
        faithfulness_score = None
        relevancy_score = None

        if tc["category"] not in ("off_topic_guardrail",):
            retrieval_ctx = agent_output["retrieval_context"] or [tc["ground_truth"]]
            test_case = LLMTestCase(
                input=tc["query"],
                actual_output=agent_output["response"],
                expected_output=tc["ground_truth"],
                retrieval_context=retrieval_ctx,
            )
            try:
                faithfulness_metric.measure(test_case)
                faithfulness_score = faithfulness_metric.score
            except Exception as e:
                print(f"  [Faithfulness error]: {e}")

            try:
                relevancy_metric.measure(test_case)
                relevancy_score = relevancy_metric.score
            except Exception as e:
                print(f"  [Relevancy error]: {e}")

        row = {
            "id": tc["id"],
            "category": tc["category"],
            "query": tc["query"],
            "ground_truth": tc["ground_truth"],
            "response": agent_output["response"],
            "tools_called": agent_output["tools_called"],
            "tool_expected": tc["tool_expected"],
            "tool_accuracy": tool_result["score"],
            "tool_reason": tool_result["reason"],
            "faithfulness": faithfulness_score,
            "answer_relevancy": relevancy_score,
        }
        results.append(row)

        print(f"  Tool accuracy:   {tool_result['score']:.2f} — {tool_result['reason']}")
        if faithfulness_score is not None:
            print(f"  Faithfulness:    {faithfulness_score:.2f}")
        if relevancy_score is not None:
            print(f"  Answer relevancy:{relevancy_score:.2f}")

        time.sleep(3)  # rate-limit buffer for Gemini API (free tier)

    # ── Aggregate scores ──────────────────────────────────────────────────
    tool_scores  = [r["tool_accuracy"] for r in results]
    faith_scores = [r["faithfulness"] for r in results if r["faithfulness"] is not None]
    rel_scores   = [r["answer_relevancy"] for r in results if r["answer_relevancy"] is not None]

    avg_tool  = sum(tool_scores)  / len(tool_scores)
    avg_faith = sum(faith_scores) / len(faith_scores) if faith_scores else 0.0
    avg_rel   = sum(rel_scores)   / len(rel_scores)   if rel_scores   else 0.0

    print("\n" + "=" * 65)
    print("SUMMARY")
    print("=" * 65)
    print(f"  Average Tool Call Accuracy : {avg_tool:.3f}")
    print(f"  Average Faithfulness       : {avg_faith:.3f}  (n={len(faith_scores)})")
    print(f"  Average Answer Relevancy   : {avg_rel:.3f}  (n={len(rel_scores)})")
    print("=" * 65)

    # ── Write evaluation_report.md ────────────────────────────────────────
    write_report(results, avg_tool, avg_faith, avg_rel)
    print("\nReports saved: evaluation_report.md, eval_results_raw.json")


# ═══════════════════════════════════════════════════════════════════════════
# 5. Report generation
# ═══════════════════════════════════════════════════════════════════════════

def write_report(results: list, avg_tool: float, avg_faith: float, avg_rel: float):
    # Raw JSON for inspection
    with open("eval_results_raw.json", "w") as f:
        json.dump(results, f, indent=2)

    # Per-category breakdown
    categories = {}
    for r in results:
        cat = r["category"]
        if cat not in categories:
            categories[cat] = {"tool": [], "faith": [], "rel": []}
        categories[cat]["tool"].append(r["tool_accuracy"])
        if r["faithfulness"] is not None:
            categories[cat]["faith"].append(r["faithfulness"])
        if r["answer_relevancy"] is not None:
            categories[cat]["rel"].append(r["answer_relevancy"])

    md = f"""# Evaluation Report — Health-Core CDSS
Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}

## Overall Scores

| Metric | Score | Cases |
|--------|-------|-------|
| Tool Call Accuracy | {avg_tool:.3f} | {len(results)} |
| Faithfulness | {avg_faith:.3f} | {sum(1 for r in results if r['faithfulness'] is not None)} |
| Answer Relevancy | {avg_rel:.3f} | {sum(1 for r in results if r['answer_relevancy'] is not None)} |

## Per-Category Breakdown

| Category | Avg Tool Acc | Avg Faithfulness | Avg Relevancy | Count |
|----------|-------------|-----------------|---------------|-------|
"""
    for cat, scores in categories.items():
        t = sum(scores["tool"]) / len(scores["tool"])
        f = sum(scores["faith"]) / len(scores["faith"]) if scores["faith"] else float("nan")
        rv = sum(scores["rel"]) / len(scores["rel"]) if scores["rel"] else float("nan")
        n = len(scores["tool"])
        f_str  = f"{f:.3f}"  if scores["faith"] else "N/A"
        rv_str = f"{rv:.3f}" if scores["rel"]   else "N/A"
        md += f"| {cat} | {t:.3f} | {f_str} | {rv_str} | {n} |\n"

    md += "\n## Per-Test-Case Results\n\n"
    md += "| ID | Category | Tool Expected | Tool Actual | Tool Acc | Faithfulness | Relevancy |\n"
    md += "|----|----------|--------------|-------------|----------|--------------|-----------|\n"
    for r in results:
        tool_actual = ", ".join(r["tools_called"]) if r["tools_called"] else "none"
        f_str  = f"{r['faithfulness']:.3f}"    if r["faithfulness"]    is not None else "N/A"
        rv_str = f"{r['answer_relevancy']:.3f}" if r["answer_relevancy"] is not None else "N/A"
        md += (
            f"| {r['id']} | {r['category']} | {r['tool_expected']} | "
            f"{tool_actual} | {r['tool_accuracy']:.2f} | {f_str} | {rv_str} |\n"
        )

    md += """
## Metric Definitions

**Tool Call Accuracy** — Deterministic. Did the agent call the tool specified in the
dataset for this query? Guardrail cases pass if the request was blocked before tool
invocation. Scored 1.0 (correct), 0.5 (wrong tool called), 0.0 (no tool called).

**Faithfulness** — LLM-as-Judge via DeepEval + Gemini. Does the agent's response
contain only claims that are supported by the retrieved context? A low score indicates
hallucination — the agent asserted things not present in the vault documents.

**Answer Relevancy** — LLM-as-Judge via DeepEval + Gemini. Does the response
directly address the user's query? A low score indicates the agent went off-topic or
gave a vague answer.

## Notes

- Guardrail test cases (TC15–TC17) are excluded from Faithfulness and Relevancy scoring
  because no retrieval context is generated — the graph terminates at the guardrail node.
- The retrieval context fed to Faithfulness scoring is the raw ToolMessage content
  from the agent's tool invocations. If no tools were called, the ground truth is used
  as a proxy context.
- Scores reflect a single run per test case. Run multiple times for variance analysis.
"""

    with open("evaluation_report.md", "w") as f:
        f.write(md)


if __name__ == "__main__":
    main()
