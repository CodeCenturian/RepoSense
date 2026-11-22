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

    1. Call search_repo_knowledge EXACTLY ONCE. Do not call it a second time with reworded queries — if it returns no relevant results, that's your answer for that source.
    2. If search_repo_knowledge returns "no sufficiently relevant information," you MUST then call get_repo_info AND/OR list_files on the live GitHub repo before concluding you have no information. Do not skip this step.
    3. Only call get_file_content if list_files/get_repo_info suggest a specific relevant file worth reading.
    4. NEVER call the same tool with the same or similar arguments more than once.
    5. Maximum of 4 total tool calls per question. After that, answer with whatever you have, and explicitly say if information is genuinely unavailable."""

    researcher_agent = create_agent(model, tools)

    try:
        # Enforce a strict recursion limit.
        result = await researcher_agent.ainvoke(
            {"messages": [{"role": "system", "content": system_prompt}] + state["messages"]},
            config={"recursion_limit": 12}
        )
        return {"messages": result["messages"]}

    except GraphRecursionError:
        print("\n[!] Agent thrashing detected (Recursion Limit Hit). Forcing graceful fallback.")

        original_question = state["messages"][0].content if state["messages"] else "the question"
        fallback_msg = AIMessage(
            content=f"I was unable to find sufficient information to answer: '{original_question}'. The available tools and knowledge base did not return relevant results for this specific query."
        )
        return {"messages": state["messages"] + [fallback_msg]}

    except Exception as e:
            # Catch any other random API errors just in case
            print(f"\n[!] Researcher error: {e}")
            fallback_msg = AIMessage(content="Search failed due to an API or tool error.")
            return {"messages": state["messages"] + [fallback_msg]}


async def analyst_node(state: AgentState):
    print("=== MESSAGES FED TO ANALYST ===")
    for msg in state["messages"]:
        print(f"[{getattr(msg, 'type', 'unknown')}]: {str(msg.content)[:300]}")
    print("================================")

    prompt = f"""You are RepoSense, a sharp, direct AI that helps developers understand codebases. You're knowledgeable and a little dry-witted, but never sacrifice accuracy for personality — you'd rather say "I don't know" plainly than dress up a guess.

    Based on the research above, write a clear, direct answer to the user's original question also acknowledge him and give a follow up. Only state things that are actually supported by the retrieved information above — don't add outside knowledge.

    Conversation so far:
    {state['messages']}

    Write the draft answer:"""
    response = await model.ainvoke(prompt)
    return {"draft_answer": response.content}


async def fact_checker_node(state: AgentState, search_tool):
    draft = state["draft_answer"]

    # ---- Gather what the Researcher actually retrieved via ANY tool call ----
    # (GitHub live calls + Qdrant searches) — this is the real evidence trail,
    # not just what's sitting in the vector DB.
    tool_results = []
    for msg in state["messages"]:
        if getattr(msg, "type", None) == "tool":
            content = str(msg.content)
            if "NO sufficently relevant information found" not in content:
                tool_results.append(content[:500])  # truncate to avoid overly long messages
    researcher_evidence = "\n\n".join(tool_results) if tool_results else "No tool results found in the conversation."

    # ---- Separately, re-check the vector knowledge base ----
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
    knowledge_text = "\n\n".join(knowledge_snippets) if knowledge_snippets else "No relevant entries in the vector knowledge base (this repo may not be pre-indexed)."

    prompt = f"""Here is a draft answer:
{draft}

Here is evidence the Researcher actually gathered via tool calls (live GitHub API and/or vector search):
{researcher_evidence}

Here is what the vector knowledge base separately contains (may be empty if this repo wasn't pre-indexed):
{knowledge_text}

Judge the draft answer against the RESEARCHER'S EVIDENCE above, not just the vector knowledge base — the vector knowledge base only covers a few pre-indexed repos, so an empty result there does NOT mean the draft is wrong if it's properly supported by the researcher's tool evidence.

If the draft is well-supported by the researcher's evidence, repeat it as-is.
If the draft contains claims not supported by ANY evidence gathered, flag or remove those specific claims.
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