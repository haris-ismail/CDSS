import streamlit as st
from langchain_core.messages import HumanMessage

from guardrails_config import sanitize_output
from multi_agent_graph import app


def _extract_text(content) -> str:
    """Normalize Gemini message content into plain text for display."""
    if isinstance(content, list):
        text = " ".join(
            c.get("text", "") if isinstance(c, dict) else str(c) for c in content
        )
    else:
        text = str(content)
    return sanitize_output(text)


st.set_page_config(page_title="Health-Core: Autonomous Physician", layout="wide")

st.title("🏥 Health-Core Autonomous CDSS")
st.markdown("---")

# 1. Sidebar for Patient Info & System Info
with st.sidebar:
    st.header("Patient Profile")
    st.write("**Name:** Haris Ismail")
    st.write("**Allergies:** Penicillin")
    st.write("**History:** Asthma, Social Anxiety")
    st.markdown("---")
    st.info("System: Gemini flash model + CDC/WHO Clinical Safety Vault")

# 2. Chat Interface
if "messages" not in st.session_state:
    # list of {"role": "user"/"assistant", "content": str}
    st.session_state.messages = []

# Display existing chat
for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])

# 3. Input & Agent Execution
prompt = st.chat_input("Describe your symptoms in detail...")

if prompt:
    # Show user message
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    # Stream researcher + validator in one go
    with st.chat_message("assistant"):
        status_placeholder = st.empty()
        status_placeholder.markdown("🔍 **Researcher** investigating Clinical Safety Vault...")

        config = {"configurable": {"thread_id": "haris-test-01"}}

        final_output = ""
        for event in app.stream(
            {"messages": [HumanMessage(content=prompt)], "triage_category": "physical"},
            config,
            stream_mode="values",
        ):
            last_msg = event["messages"][-1]
            text = _extract_text(last_msg.content)

            if not text or text == "[]":
                continue

            # When research is done, validator takes over
            if "FINAL_RESEARCH_COMPLETE" in text:
                status_placeholder.markdown(
                    "⚕️ **Validator** generating final Diagnosis, Medication, and Dosage..."
                )

            final_output = text

        status_placeholder.empty()
        st.markdown(final_output or "_No response generated._")
        st.session_state.messages.append({"role": "assistant", "content": final_output})

