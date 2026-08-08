import asyncio
import os
from dotenv import load_dotenv
from langchain_groq import ChatGroq
from langchain_mcp_adapters.client import MultiServerMCPClient
from langgraph.graph import StateGraph,  END
from langgraph.graph.message import add_messages
from typing import TypedDict, Annotated

load_dotenv()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

client = MultiServerMCPClient({
    "github":{
        "command":"python",
        "args": [os.path.join(BASE_DIR, "..", "mcp_servers","github_server.py")],
        "transport":"stdio",
    },
    "search":{
        "command":"python",
        "args": [os.path.join(BASE_DIR, "..", "mcp_servers","search_server.py")],
        "transport":"stdio",
    },
})

model = ChatGroq(model="openai/gpt-oss-120b",api_key=os.environ.get("GROQ_API_KEY"),temperature=0)

# AgentState is the shared memory that flows between nodes — each node reads from it and adds to it
# researcher_node reuses your existing tool-calling agent pattern, just as the first step now instead of the whole thing
# analyst_node is a plain LLM call, no tools — just synthesizing what the researcher found
# fact_checker_node is the actual differentiator — it independently re-queries Qdrant and cross-checks, rather than just trusting the analyst

# shared state that flows through the graph, LangGraph needs TypedDict because it must know the exact shape of your state (which fields exist and their types) to merge updates across nodes automatically.

#A normal class or dict doesn’t give LangGraph that declared shape, so it can’t safely combine changes from different steps.
class AgentState(TypedDict):
    messages: Annotated[list, add_messages]
    draft_answer: str
    final_answer: str


async def researcher_node(state, tools):
    from langchain.agents import create_agent
    system_prompt = """You are a research assistant. Follow these rules strictly:

    1. For any question, call search_repo_knowledge EXACTLY ONCE first.
    2. Read the result. If it answers the question, STOP — respond with your answer immediately. Do not call any more tools.
    3. Only call additional tools (get_file_content, list_files) if search_repo_knowledge's result is clearly insufficient — and even then, call at most ONE additional tool before answering.
    4. NEVER call the same tool with the same or similar arguments more than once.
    5. Maximum of 2 tool calls total per question. After 2 tool calls, you MUST answer with whatever information you have, even if incomplete."""

    researcher_agent = create_agent(model, tools)
    result = await researcher_agent.ainvoke(
        {"messages": [{"role": "system", "content": system_prompt}] + state["messages"]},
        config={"recursion_limit": 15}
    )
    return {"messages": result["messages"]}

async def analyst_node(state: AgentState):
    prompt = f"""Based on the research above, write a clear, direct answer to the user's original question. Only state things that are actually supported by the retrieved information above — don't add outside knowledge.

    Conversation so far:
    {state['messages']}

    Write the draft answer:"""
    response = await model.ainvoke(prompt)
    return {"draft_answer": response.content}

async def fact_checker_node(state: AgentState, search_tool):
    draft = state["draft_answer"]

    # Use the search tool to fact-check the draft answer
    check_result = await search_tool.ainvoke({"query": draft[:200]})

    prompt = f"""Here is a draft answer:
    {draft}

    Here is what the knowledge base actually contains on this topic:
    {check_result}

    If the draft answer is well-supported by the knowledge base, repeat it as-is.
    If any part of the draft is NOT supported by the knowledge base, rewrite the answer to remove or flag the unsupported claim.
    Final answer:"""
    response = await model.ainvoke(prompt)
    return {"final_answer": response.content}


async def researcher_wrapper(state, tools):
    return await researcher_node(state, tools)


async def fact_checker_wrapper(state, search_tool):
    return await fact_checker_node(state, search_tool)


async def build_graph():
    tools = await client.get_tools()
    search_tool = next(t for t in tools if t.name == "search_repo_knowledge")

    # bind the extra arguments (tools, search_tool) into new async functions
    # LangGraph can call with just `state`, since it can't pass extra args itself
    async def researcher_node_bound(state):
        return await researcher_wrapper(state, tools)

    async def fact_checker_node_bound(state):
        return await fact_checker_wrapper(state, search_tool)

    graph = StateGraph(AgentState)
    graph.add_node("researcher", researcher_node_bound)
    graph.add_node("analyst", analyst_node)
    graph.add_node("fact_checker", fact_checker_node_bound)

    graph.set_entry_point("researcher")
    graph.add_edge("researcher", "analyst")
    graph.add_edge("analyst", "fact_checker")
    graph.add_edge("fact_checker", END)

    return graph.compile()


async def main():
    app = await build_graph()

    result = await app.ainvoke({
    "messages": [{"role": "user", "content": "What is the RepoSense project about, according to CodeCenturian/Low-latency-Order-Book-Engine's README?"}],
    "draft_answer": "",
    "final_answer": ""
    })

    print("=== Final Answer ===")
    print(result["final_answer"])


if __name__ == "__main__":
    asyncio.run(main())

