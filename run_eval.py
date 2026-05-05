"""
run_eval.py — CI-Ready Automated Quality Gate for Health-Core CDSS

This script is designed to run headlessly in a CI/CD pipeline.
It reads credentials from environment variables, runs the evaluation suite,
writes a machine-readable results file (eval_results.json), and exits with:
  - code 0 if ALL metrics meet their thresholds  (build passes)
  - code 1 if ANY metric falls below its threshold (build fails)

Usage:
    # Set credentials as environment variables (never hardcoded)
    export GOOGLE_API_KEY="your_key_here"

    # Run the evaluation gate
    python run_eval.py

    # Check exit code
    echo $?  # 0 = pass, 1 = fail

Thresholds are read from eval_thresholds.json (versioned in the repo).
"""

import json
import os
import sys
import time
from datetime import datetime
from typing import Optional

# ── Ensure credentials come from environment variables ─────────────────────
if not os.environ.get("GOOGLE_API_KEY"):
    print("[FATAL] GOOGLE_API_KEY environment variable is not set.")
    print("In CI, store this in your platform's secret store (e.g. GitHub Secrets).")
    sys.exit(1)

# Windows: avoid UnicodeEncodeError when printing alert/guardrail text.
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (OSError, ValueError):
        pass

# ── DeepEval imports ────────────────────────────────────────────────────────
from deepeval.metrics import FaithfulnessMetric, AnswerRelevancyMetric
from deepeval.test_case import LLMTestCase
from deepeval.models.base_model import DeepEvalBaseLLM

# ── LangGraph / Health-Core imports ─────────────────────────────────────────
from dotenv import load_dotenv
from langchain_core.messages import HumanMessage, AIMessage, ToolMessage

load_dotenv()
from multi_agent_graph import app


# ═══════════════════════════════════════════════════════════════════════════
# 1. Gemini adapter for DeepEval
# ═══════════════════════════════════════════════════════════════════════════

class GeminiDeepEvalModel(DeepEvalBaseLLM):
    """Wraps google-generativeai so DeepEval can use Gemini as the judge."""

    def __init__(self, model_name: Optional[str] = None):
        import google.generativeai as genai
        genai.configure(api_key=os.environ["GOOGLE_API_KEY"])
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
    Returns {"response", "tools_called", "retrieval_context"}.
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
                if hasattr(msg, "tool_calls") and msg.tool_calls:
                    for tc in msg.tool_calls:
                        name = tc.get("name") if isinstance(tc, dict) else getattr(tc, "name", "")
                        if name and name not in tools_called:
                            tools_called.append(name)

                if isinstance(msg, ToolMessage):
                    content = msg.content
                    if isinstance(content, list):
                        content = " ".join(
                            c.get("text", "") if isinstance(c, dict) else str(c)
                            for c in content
                        )
                    retrieval_context.append(str(content))

                if isinstance(msg, AIMessage):
                    content = msg.content
                    if isinstance(content, list):
                        content = " ".join(
                            c.get("text", "") if isinstance(c, dict) else str(c)
                            for c in content
                        )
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
# 4. Main evaluation loop with quality gate
# ═══════════════════════════════════════════════════════════════════════════

def main():
    print("=" * 65)
    print("Health-Core CDSS — Automated Quality Gate (CI Mode)")
    print(f"Started: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 65)

    # ── Load thresholds from versioned config ─────────────────────────────
    thresholds_file = os.path.join(os.path.dirname(__file__), "eval_thresholds.json")
    with open(thresholds_file, "r") as f:
        thresholds_config = json.load(f)
    thresholds = {
        k: v["threshold"]
        for k, v in thresholds_config["metrics"].items()
    }
    print(f"\nThresholds loaded from eval_thresholds.json:")
    for metric, threshold in thresholds.items():
        print(f"  {metric}: >= {threshold}")

    # ── Load test dataset ─────────────────────────────────────────────────
    dataset_file = os.path.join(os.path.dirname(__file__), "test_dataset.json")
    with open(dataset_file, "r") as f:
        dataset = json.load(f)

    print(f"\nLoaded {len(dataset)} test cases.")

    # ── Initialize DeepEval metrics ───────────────────────────────────────
    gemini = GeminiDeepEvalModel()
    faithfulness_metric = FaithfulnessMetric(threshold=0.5, model=gemini, verbose_mode=False)
    relevancy_metric = AnswerRelevancyMetric(threshold=0.5, model=gemini, verbose_mode=False)

    results = []

    for i, tc in enumerate(dataset):
        print(f"\n[{i+1:02d}/{len(dataset)}] {tc['id']} — {tc['category']}")
        print(f"  Query: {tc['query'][:80]}{'...' if len(tc['query']) > 80 else ''}")

        thread_id = f"ci-eval-{tc['id']}-{int(time.time())}"
        agent_output = run_agent(tc["query"], thread_id)

        print(f"  Tools called: {agent_output['tools_called'] or ['none']}")
        print(f"  Response preview: {agent_output['response'][:100]}...")

        # ── Tool call accuracy ────────────────────────────────────────────
        tool_result = score_tool_accuracy(
            tc["tool_expected"],
            agent_output["tools_called"],
            agent_output["response"],
        )

        # ── DeepEval metrics (skip guardrail cases) ───────────────────────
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

        time.sleep(3)

    # ── Aggregate scores ──────────────────────────────────────────────────
    tool_scores = [r["tool_accuracy"] for r in results]
    faith_scores = [r["faithfulness"] for r in results if r["faithfulness"] is not None]
    rel_scores = [r["answer_relevancy"] for r in results if r["answer_relevancy"] is not None]

    avg_tool = sum(tool_scores) / len(tool_scores) if tool_scores else 0.0
    avg_faith = sum(faith_scores) / len(faith_scores) if faith_scores else 0.0
    avg_rel = sum(rel_scores) / len(rel_scores) if rel_scores else 0.0

    # ── Quality Gate: check thresholds ────────────────────────────────────
    gate_results = {
        "faithfulness": {
            "score": round(avg_faith, 4),
            "threshold": thresholds["faithfulness"],
            "passed": avg_faith >= thresholds["faithfulness"],
        },
        "answer_relevancy": {
            "score": round(avg_rel, 4),
            "threshold": thresholds["answer_relevancy"],
            "passed": avg_rel >= thresholds["answer_relevancy"],
        },
        "tool_accuracy": {
            "score": round(avg_tool, 4),
            "threshold": thresholds["tool_accuracy"],
            "passed": avg_tool >= thresholds["tool_accuracy"],
        },
    }

    all_passed = all(g["passed"] for g in gate_results.values())

    # ── Write machine-readable results file ───────────────────────────────
    output = {
        "timestamp": datetime.now().isoformat(),
        "test_cases_run": len(results),
        "gate_status": "PASSED" if all_passed else "FAILED",
        "metrics": gate_results,
        "per_test_results": results,
    }

    results_file = os.path.join(os.path.dirname(__file__), "eval_results.json")
    with open(results_file, "w") as f:
        json.dump(output, f, indent=2)

    # ── Print summary ─────────────────────────────────────────────────────
    print("\n" + "=" * 65)
    print("QUALITY GATE RESULTS")
    print("=" * 65)
    for metric, gate in gate_results.items():
        status = "PASS" if gate["passed"] else "FAIL"
        print(f"  {metric:20s}: {gate['score']:.4f} (threshold: {gate['threshold']})  [{status}]")
    print("-" * 65)
    print(f"  Overall gate status: {'PASSED' if all_passed else 'FAILED'}")
    print("=" * 65)
    print(f"\nResults written to: {results_file}")

    # ── Exit code: 0 = pass, 1 = fail ────────────────────────────────────
    sys.exit(0 if all_passed else 1)


if __name__ == "__main__":
    main()
