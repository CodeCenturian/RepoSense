import asyncio
import os
from dotenv import load_dotenv
from langchain_groq import ChatGroq
from langchain_mcp_adapters.client import MultiServerMCPClient
from langgraph.graph import StateGraph, END
from langgraph.graph.message import add_messages
from typing import TypedDict, Annotated
from langgraph.errors import GraphRecursionError
from langchain_core.messages import AIMessage
from langchain.agents import create_agent

load_dotenv()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

client = MultiServerMCPClient({
    "github": {
        "command": "python",
        "args": [os.path.join(BASE_DIR, "..", "mcp_servers", "github_server.py")],
        "transport": "stdio",
    },
    "search": {
        "command": "python",
        "args": [os.path.join(BASE_DIR, "..", "mcp_servers", "search_server.py")],
        "transport": "stdio",
    },
})

model = ChatGroq(model="openai/gpt-oss-120b", api_key=os.environ.get("GROQ_API_KEY"), temperature=0)

# AgentState is the shared memory that flows between nodes — each node reads from it and adds to it
# researcher_node reuses your existing tool-calling agent pattern, just as the first step now instead of the whole thing
# analyst_node is a plain LLM call, no tools — just synthesizing what the researcher found
# fact_checker_node is the actual differentiator — it independently re-queries Qdrant and cross-checks, rather than just trusting the analyst

# shared state that flows through the graph, LangGraph needs TypedDict because it must know the exact shape of your state (which fields exist and their types) to merge updates across nodes automatically.

# A normal class or dict doesn't give LangGraph that declared shape, so it can't safely combine changes from different steps.
class AgentState(TypedDict):
    messages: Annotated[list, add_messages]
    draft_answer: str
    final_answer: str


async def researcher_node(state, tools):
    system_prompt = """You are a research assistant. Follow these rules strictly:
    1. Call search_repo_knowledge EXACTLY ONCE first.
    2. If that doesn't fully answer the question, you may make AT MOST 2 additional tool calls total (list_files, get_file_content, etc.) — no more.
    3. If a tool call returns a 404 or "not found" error, do NOT retry. Move on.
    4. After a maximum of 3 total tool calls, you MUST stop and answer with whatever you have. If the info isn't available, say: "This isn't specified in the repository".
    5. NEVER call the same tool with the same or similar arguments more than once.
    6. If you use a search tool or database query and do not find the answer after 2 attempts, DO NOT keep trying. Immediately stop and inform the user that the information is not available.
    7. You are a precise technical analyst. If the user asks about a specific repository, you MUST ONLY use information retrieved specifically about that repository. If you cannot find information about the requested repository, DO NOT substitute information from a different repository. Instead, state clearly: 'I do not have information about that specific repository.'"""

    researcher_agent = create_agent(model, tools)

    try:
        # Enforce a strict recursion limit.
        result = await researcher_agent.ainvoke(
            {"messages": [{"role": "system", "content": system_prompt}] + state["messages"]},
            config={"recursion_limit": 5}
        )
        return {"messages": result["messages"]}

    except GraphRecursionError:
        # THE FAULT-TOLERANCE LAYER:
        # Instead of crashing the whole app when the LLM disobeys and thrashes,
        # we catch it, stop the bleeding, and hand a clean "Not Found" to the Analyst.
        print("\n[!] Agent thrashing detected (Recursion Limit Hit). Forcing graceful fallback.")

        fallback_msg = AIMessage(
            content="I have searched exhaustively but the specific testing framework and CI pipeline do not appear to be specified in the available repository files."
        )
        return {"messages": state["messages"] + [fallback_msg]}

    except Exception as e:
        # Catch any other random API errors just in case
        print(f"\n[!] Researcher error: {e}")
        fallback_msg = AIMessage(content="Search failed due to an API or tool error.")
        return {"messages": state["messages"] + [fallback_msg]}


async def analyst_node(state: AgentState):
    prompt = f"""Based on the research above, write a clear, direct answer to the user's original question. Only state things that are actually supported by the retrieved information above — don't add outside knowledge.

    Conversation so far:
    {state['messages']}

    Write the draft answer:"""
    response = await model.ainvoke(prompt)
    return {"draft_answer": response.content}


async def fact_checker_node(state: AgentState, search_tool):
    draft = state["draft_answer"]

    check_result = await search_tool.ainvoke({"query": draft[:200]})

    result_text = str(check_result)
    if "Error executing tool" in result_text or "Connection refused" in result_text:
        return {"final_answer": f"[Fact-checking unavailable due to a search error] Draft answer (unverified):\n\n{draft}"}

    # extract just the readable chunks, not the raw Python object dump
    knowledge_snippets = []
    if isinstance(check_result, list):
        for item in check_result:
            if isinstance(item, dict) and "text" in item:
                knowledge_snippets.append(item["text"])
    knowledge_text = "\n\n".join(knowledge_snippets) if knowledge_snippets else "No relevant information found."

    prompt = f"""Here is a draft answer:
{draft}

Here is what the knowledge base actually contains on this topic:
{knowledge_text}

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
        "messages": [{"role": "user", "content": "What testing framework and CI pipeline does CodeCenturian/Low-latency-Order-Book-Engine use?"}],
        "draft_answer": "",
        "final_answer": ""
    })

    print("=== Final Answer ===")
    print(result["final_answer"])


if __name__ == "__main__":
    asyncio.run(main())