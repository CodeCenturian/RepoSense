import asyncio
import os
import json

from ingest import ingest_text
from langchain_mcp_adapters.client import MultiServerMCPClient


def extract_text(tool_result):
    # layer 1: MCP wraps content in a list of content blocks
    if isinstance(tool_result, list):
        raw = tool_result[0]["text"]
    else:
        raw = tool_result

    # layer 2: your get_file_content tool wraps the actual text in {"result": "..."}
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            if "error" in parsed:
                return None  # signal: don't ingest this, it's an error message not real content
            if "result" in parsed:
                return parsed["result"]
    except (json.JSONDecodeError, TypeError):
        pass

    return raw


SERVER_PATH = os.path.join(os.path.dirname(__file__), "..", "mcp_servers", "github_server.py")

client = MultiServerMCPClient({
    "github": {
        "command": "python",
        "args": [SERVER_PATH],
        "transport": "stdio",
    }
})


async def ingest_repo(owner, repo, key_files):
    """
    owner, repo: the GitHub repo to pull from
    key_files: additional file paths inside the repo to ingest, besides README.md
               (README.md is always fetched automatically — don't include it here)
    """

    tools = await client.get_tools()
    tool_map = {t.name: t for t in tools}

    get_file_content_tool = tool_map["get_file_content"]

    readme_result = await get_file_content_tool.ainvoke({
        "owner": owner,
        "repo": repo,
        "path": "README.md"
    })
    readme_text = extract_text(readme_result)
    if readme_text:
        ingest_text(readme_text, source_name=f"{owner}/{repo}-README.md")
    else:
        print(f"Skipped {owner}/{repo}-README.md — error or missing content")

    for file_path in key_files:
        file_result = await get_file_content_tool.ainvoke({
            "owner": owner,
            "repo": repo,
            "path": file_path
        })

        file_text = extract_text(file_result)
        if file_text:
            ingest_text(file_text, source_name=f"{owner}/{repo}-{file_path}")
        else:
            print(f"Skipped {owner}/{repo}-{file_path} — error or missing content")


async def main():
    await ingest_repo(
        owner="CodeCenturian",
        repo="Low-latency-Order-Book-Engine",
        key_files=["src/order_book.cpp"]
    )

    await ingest_repo(
        owner="CodeCenturian",
        repo="Baskit",
        key_files=[]  # README.md already fetched automatically above, don't duplicate it
    )


if __name__ == "__main__":
    asyncio.run(main())