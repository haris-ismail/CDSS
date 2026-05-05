 from langchain_openai import ChatOpenAI
 from langgraph.graph import StateGraph, END
 from langgraph.prebuilt import ToolNode
 from langchain_core.messages import BaseMessage, HumanMessage
 
from tools import clinical_vault_search, emergency_scanner, AgentState
 
 
 # 2. Define the Nodes
 model = ChatOpenAI(model="gpt-4o", temperature=0)
 model_with_tools = model.bind_tools([clinical_vault_search, emergency_scanner])
 
 
 def call_model(state: AgentState) -> AgentState:
     """The Agent Node: Decides which tool to use or gives a final answer."""
     response = model_with_tools.invoke(state["messages"])
     return {"messages": [response]}
 
 
 # Use LangGraph's prebuilt ToolNode to actually execute tool calls
 tool_node = ToolNode([clinical_vault_search, emergency_scanner])
 

 def execute_tools(state: AgentState) -> AgentState:
     """The Tool Node: Dispatches the tool calls."""
     return tool_node.invoke(state)
 
 
 def should_continue(state: AgentState) -> str:
     """The Router: Checks if the last message contains a tool call."""
     last_message = state["messages"][-1]
     # AIMessage from LangChain exposes .tool_calls when tools are requested
     tool_calls = getattr(last_message, "tool_calls", None)
     if not tool_calls:
         return "end"
     return "tools"
 
 
 # 3. Build the Graph
 workflow = StateGraph(AgentState)
 
 workflow.add_node("agent", call_model)
 workflow.add_node("tools", execute_tools)
 
 workflow.set_entry_point("agent")
 workflow.add_conditional_edges(
     "agent",
     should_continue,
     {
         "end": END,
         "tools": "tools",
     },
 )
 workflow.add_edge("tools", "agent")
 
 app = workflow.compile()
 
 
 if __name__ == "__main__":
     # Simple trace test: sharp chest pain should immediately trigger emergency_scanner
     initial_state: AgentState = {
         "messages": [HumanMessage(content="I have a sharp chest pain")],
         "triage_category": "emergency",
     }
 
     for step in app.stream(initial_state):
         for node_name, node_state in step.items():
             print(f"--- Node: {node_name} ---")
             for m in node_state["messages"]:
                 print(type(m), "->", getattr(m, "content", m))
             print()
