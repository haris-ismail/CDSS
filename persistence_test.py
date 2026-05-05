from langchain_core.messages import HumanMessage

from multi_agent_graph import app

THREAD_ID = "persistence-demo-thread"
config = {"configurable": {"thread_id": THREAD_ID}}


def auto_resume(config):
    """Silently resume past any HITL breakpoint in test/persistence context."""
    state = app.get_state(config)
    while state.next and "validator" in state.next:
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
        state = app.get_state(config)


def send_message(text: str):
    for event in app.stream(
        {
            "messages": [HumanMessage(content=text)],
            "triage_category": "physical",
        },
        config=config,
        stream_mode="values",
    ):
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
    auto_resume(config)


def show_history():
    state = app.get_state(config)
    print("\n--- Saved Message History ---")
    for msg in state.values.get("messages", []):
        content = msg.content
        if isinstance(content, list):
            content = " ".join(
                c.get("text", "") if isinstance(c, dict) else str(c)
                for c in content
            )
        print(f"  [{msg.__class__.__name__}]: {content[:120]}...")
    print("----------------------------\n")


if __name__ == "__main__":
    print("=== PERSISTENCE TEST ===")
    print(f"Thread ID: {THREAD_ID}\n")
    # Check if prior history exists
    state = app.get_state(config)
    existing = state.values.get("messages", [])
    if existing:
        print(f"[RECOVERY] Found {len(existing)} messages from a previous session.")
        print("The agent remembers the prior conversation:\n")
        show_history()
        followup = input("Send a follow-up message to test memory: ").strip()
        send_message(followup)
    else:
        print("[NEW SESSION] No prior history found. Starting fresh.\n")
        send_message("I have chest pain and shortness of breath.")
        show_history()
        print("Now STOP this script (Ctrl+C), re-run it with the same thread_id,")
        print("and it will recover the session above.")
