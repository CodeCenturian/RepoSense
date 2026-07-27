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
    }
})

async def main():
    tools = await client.get_tools() # Get the tools from the MCP server
    model = ChatGroq(model="openai/gpt-oss-120b",api_key = os.getenv("GROQ_API_KEY"), temperature=0)

    agent = create_agent(model, tools)

    # passing a raw string will throw an input validation error
    chat_response = await agent.ainvoke({
    "messages": [{
        "role": "user",
        "content": "what are the open issues on facebook/react and how many of them are labeled as 'good first issue'?"
        }]
    })

    print(chat_response);

if __name__ == "__main__":
    import asyncio
    asyncio.run(main())

    