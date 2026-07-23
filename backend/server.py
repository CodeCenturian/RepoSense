from mcp.server.fastmcp import FastMCP
import os, httpx
from dotenv import load_dotenv

load_dotenv()

GITHUB_TOKEN = os.getenv("GITHUB_TOKEN")

mcp = FastMCP("Github Wrapper")

@mcp.tool()
async def get_repo_info(owner: str, repo: str) -> dict:
    # Get the basic information of a GitHub repository.
    url = f"https://api.github.com/repos/{owner}/{repo}"
    headers = {"Authorization": f"Bearer {GITHUB_TOKEN}"}

    async with httpx.AsyncClient() as client:
        response = await client.get(url, headers)
        response.raise_for_status()
        return response.json()