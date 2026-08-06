from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain.agents import create_agent
from langchain_groq import ChatGroq
from dotenv import load_dotenv
import os

load_dotenv()

client  = MultiServerMCPClient({
    "github": {
        "command" : "python",
        "args" : ["mcp_servers/github_server.py"],
        "transport": "stdio",
    },
    "search":{
        "command" : "python",
        "args" : ["mcp_servers/search_server.py"],
        "transport": "stdio",
    }
})

async def main():
    tools = await client.get_tools() # Get the tools from the MCP server
    model = ChatGroq(model="openai/gpt-oss-120b",api_key = os.getenv("GROQ_API_KEY"), temperature=0)

    agent = create_agent(model, tools)

    # # passing a raw string will throw an input validation error
    # chat_response = await agent.ainvoke({
    # "messages": [{
    #     "role": "user",
    #     "content": "what are the open issues on facebook/react and how many of them are labeled as 'good first issue'?"
    #     }]
    # })

    # print(chat_response);

     # Test 1 — should trigger search_repo_knowledge (conceptual/stored knowledge question)
    result1 = await agent.ainvoke({
        "messages": [{"role": "user", "content": "What does the RepoSense project do?"}]
    })
    print("=== TEST 1 ===")
    for msg in result1["messages"]:
        if hasattr(msg, "tool_calls") and msg.tool_calls:
            print("Tool called:", msg.tool_calls[0]["name"])
    print(result1["messages"][-1].content)

    # Test 2 — should trigger a GitHub tool (live data question)
    result2 = await agent.ainvoke({
        "messages": [{"role": "user", "content": "What are the open issues on facebook/react?"}]
    })
    print("=== TEST 2 ===")
    for msg in result2["messages"]:
        if hasattr(msg, "tool_calls") and msg.tool_calls:
            print("Tool called:", msg.tool_calls[0]["name"])
    print(result2["messages"][-1].content)


if __name__ == "__main__":
    import asyncio
    asyncio.run(main())

