from langchain_core.messages import AIMessage, HumanMessage

from multi_agent_graph import app


def run_with_hitl(user_input: str, thread_id: str):
    config = {"configurable": {"thread_id": thread_id}}
    # --- Step 1: Stream until the graph pauses ---
    print("\n[SYSTEM] Running Researcher agent...\n")
    for event in app.stream(
        {
            "messages": [HumanMessage(content=user_input)],
            "triage_category": "physical",
        },
        config=config,
        stream_mode="values",
    ):
        messages = event.get("messages", [])
        if messages:
            last = messages[-1]
            content = last.content
            # Flatten list-type content (Gemini sometimes returns a list)
            if isinstance(content, list):
                content = " ".join(
                    c.get("text", "") if isinstance(c, dict) else str(c)
                    for c in content
                )
            print(f"[{last.__class__.__name__}]: {content}\n")
    # --- Step 2: Check if graph is paused at the breakpoint ---
    state = app.get_state(config)
    if state.next and "validator" in state.next:
        print("\n" + "=" * 60)
        print("[HITL PAUSE] Graph interrupted before Validator node.")
        print("=" * 60)
        # Show the last researcher message for review
        messages = state.values.get("messages", [])
        for msg in reversed(messages):
            if hasattr(msg, "content") and "FINAL_RESEARCH_COMPLETE" in str(msg.content):
                content = msg.content
                if isinstance(content, list):
                    content = " ".join(
                        c.get("text", "") if isinstance(c, dict) else str(c)
                        for c in content
                    )
                print(f"\n[Researcher's Proposed Plan]:\n{content}\n")
                break
        print("=" * 60)
        print("Options:")
        print("  [1] Proceed — run Validator with current research")
        print("  [2] Edit   — modify the researcher's output before Validator runs")
        print("  [3] Cancel — abort this request")
        print("=" * 60)
        choice = input("\nEnter choice (1/2/3): ").strip()
        if choice == "1":
            # --- Resume graph as-is ---
            print("\n[SYSTEM] Proceeding to Validator...\n")
            for event in app.stream(None, config=config, stream_mode="values"):
                messages = event.get("messages", [])
                if messages:
                    last = messages[-1]
                    content = last.content
                    if isinstance(content, list):
                        content = " ".join(
                            c.get("text", "") if isinstance(c, dict) else str(c)
                            for c in content
                        )
                    print(f"[{last.__class__.__name__}]: {content}\n")
        elif choice == "2":
            # --- State editing: human modifies the researcher output ---
            print("\nEnter your edited research summary.")
            print("This will replace the last Researcher message before Validator runs.")
            print("(Type your text, then press Enter twice to finish)\n")
            lines = []
            while True:
                line = input()
                if line == "":
                    break
                lines.append(line)
            edited_content = "\n".join(lines) + "\nFINAL_RESEARCH_COMPLETE"
            # Update state with edited message
            app.update_state(
                config,
                {"messages": [AIMessage(content=edited_content)]},
                as_node="researcher",
            )
            print("\n[SYSTEM] State updated. Resuming with edited research...\n")
            for event in app.stream(None, config=config, stream_mode="values"):
                messages = event.get("messages", [])
                if messages:
                    last = messages[-1]
                    content = last.content
                    if isinstance(content, list):
                        content = " ".join(
                            c.get("text", "") if isinstance(c, dict) else str(c)
                            for c in content
                        )
                    print(f"[{last.__class__.__name__}]: {content}\n")
        elif choice == "3":
            print("\n[SYSTEM] Request cancelled by human. Graph aborted.\n")
        else:
            print("\n[SYSTEM] Invalid choice. Aborting.\n")
    else:
        print("\n[SYSTEM] Graph completed without interruption.\n")


if __name__ == "__main__":
    thread = input("Enter thread_id (or press Enter for 'hitl-demo-01'): ").strip()
    if not thread:
        thread = "hitl-demo-01"
    symptom = input("Enter patient symptoms: ").strip()
    run_with_hitl(symptom, thread)
