from mcp.server.fastmcp import FastMCP
import os, httpx
from dotenv import load_dotenv

import base64, json

load_dotenv()

GITHUB_TOKEN = os.getenv("GITHUB_TOKEN")

mcp = FastMCP("Github Wrapper")

# -------------------------------------------------
#THis is a helper function meant to handle the HTTP error handling


# ------------------------------------------------

@mcp.tool()
async def get_repo_info(owner: str, repo: str) -> dict:
    owner = owner.strip()
    repo = repo.strip()

    # Get the basic information of a GitHub repository.
    url = f"https://api.github.com/repos/{owner}/{repo}"
    headers = {"Authorization": f"Bearer {GITHUB_TOKEN}"}

    async with httpx.AsyncClient() as client:
        response = await client.get(url, headers=headers)
        response.raise_for_status()
        return response.json()

@mcp.tool()
async def list_files(owner:str, repo:str, path:str = "") -> list:
    owner = owner.strip()
    repo = repo.strip()
    path = path.strip()

    # List files in a GitHub repository at a specific path.
    url = f"https://api.github.com/repos/{owner}/{repo}/contents/{path}"
    headers = {"Authorization": f"Bearer {GITHUB_TOKEN}"}

    async with httpx.AsyncClient() as client:
        response = await client.get(url, headers=headers)
        response.raise_for_status()
        return response.json()

@mcp.tool()
async def get_file_content(owner:str, repo:str, path:str) -> str:
    owner = owner.strip()
    repo = repo.strip()
    path = path.strip()

    # Get the content of a specific file in a GitHub repository.
    url = f"https://api.github.com/repos/{owner}/{repo}/contents/{path}"
    headers = {"Authorization": f"Bearer {GITHUB_TOKEN}"}

    async with httpx.AsyncClient() as client:
        response = await client.get(url, headers=headers)
        response.raise_for_status()
        data = response.json() # here it is in encoded format (base64)

        # Check if it is actually a file (directories don't have 'content')
        if isinstance(data, dict) and "content" in data:
            # Removed the invalid .content attribute
            content = base64.b64decode(data['content']).decode('utf-8')
            return json.dumps({"result": content})

        # Safe fallback if the path was a directory instead of a file
        return json.dumps({"result": f"Path is a directory or missing content. Raw data: {data}"})


@mcp.tool()
async def list_issues(owner:str, repo:str, state:str = "open", limit=10) -> list:
    owner = owner.strip()
    repo = repo.strip()
    state = state.strip().lower()
    limit = int(limit)

    # List open issues in a GitHub repository.
    url = f"https://api.github.com/repos/{owner}/{repo}/issues"
    headers = {"Authorization": f"Bearer {GITHUB_TOKEN}"}
    params = {"state": state, "per_page": limit}

    #follow_redirects handles if the repo is a fork and redirects to the original repo, so we can still get the issues
    async with httpx.AsyncClient(follow_redirects=True) as client:
        response = await client.get(url, headers=headers, params=params)
        response.raise_for_status()
        issues =  response.json() #the response is already a list of issues which is not encoded, so we can return it directly

        #if no issue was found, return a message instead of an empty list
        if(len(issues) == 0) :
            return [{"result": "No issues found."}]

        return issues

if __name__ == "__main__":
    mcp.run()