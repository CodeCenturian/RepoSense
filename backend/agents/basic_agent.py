from langchain_mcp_adapters.client import MultiServerMCPClient
from langgraph.prebuilt import create_react_agent
from langchain_google_genai import ChatGoogleGenerativeAI

client  = MultiServerMCPClient({
    "github": {
        "command" : "python",
        "args" : ["backend/mcp_servers/github_server.py"],
        "transport": "stdio",
    }
})

async def main():
    tools = await client.get_tools() # Get the tools from the MCP server
    model = ChatGoogleGenerativeAI(model="gemini-2.5-flash-lite", temperature=0)

    agent = create_react_agent(model, tools)

    # passing a raw string will throw an input validation error
    chat_response = await agent.ainvoke({
    "messages": [{
        "role": "user",
        "content": "List the files in the 'langchain' repository owned by 'hwchase17' at the root path."
        }]
    })

    print(chat_response);

if __name__ == "__main__":
    import asyncio
    asyncio.run(main())

