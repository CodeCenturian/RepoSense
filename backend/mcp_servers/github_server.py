from mcp.server.fastmcp import FastMCP
import os, httpx
from dotenv import load_dotenv

import base64, json

load_dotenv()

GITHUB_TOKEN = os.getenv("GITHUB_TOKEN")
if not GITHUB_TOKEN:
    raise RuntimeError("GITHUB_TOKEN not found in environment variables. Please set it in your .env file.")

mcp = FastMCP("Github Wrapper")

# -------------------------------------------------
#THis is a helper function meant to handle the HTTP response handling

async def handle_http_response(url:str, headers:dict, params:dict = None):
    async with httpx.AsyncClient(follow_redirects=True, timeout=15.0) as client:
        response = await client.get(url, headers=headers, params=params)

        if(response.status_code == 404):
            return None, "Error: Repo or path not found. Check spelling."
        if(response.status_code == 403):
            remaining = response.headers.get("X-RateLimit-Remaining","?")
            return None, f"Error: Rate limit exceeded. Remaining requests: {remaining}. Please try again later."

        response.raise_for_status()
        return response.json(), None

# ------------------------------------------------

@mcp.tool()
async def get_repo_info(owner: str, repo: str) -> dict:
    owner = owner.strip()
    repo = repo.strip()

    # Get the basic information of a GitHub repository.
    url = f"https://api.github.com/repos/{owner}/{repo}"
    headers = {"Authorization": f"Bearer {GITHUB_TOKEN}"}

    data, error = await handle_http_response(url, headers)
    if error:
        return {"error": error}

    if not data:
        return {"message": f"No data found for repository {owner}/{repo}."}

    return data

    # async with httpx.AsyncClient() as client:
    #     response = await client.get(url, headers=headers)
    #     response.raise_for_status()
    #     return response.json()

@mcp.tool()
async def list_files(owner:str, repo:str, path:str = "") -> list:
    owner = owner.strip()
    repo = repo.strip()
    path = path.strip()

    # List files in a GitHub repository at a specific path.
    url = f"https://api.github.com/repos/{owner}/{repo}/contents/{path}"
    headers = {"Authorization": f"Bearer {GITHUB_TOKEN}"}

    # async with httpx.AsyncClient() as client:
    #     response = await client.get(url, headers=headers)
    #     response.raise_for_status()
    #     return response.json()

    data, error = await handle_http_response(url, headers)
    if error:
        return [{"error": error}]
    if not data:
        return [{"message": f"No data found for path '{path}' in repository {owner}/{repo}."}]

    # FIX: If the path was a file instead of a directory, GitHub returns a dict. Wrap it in a list to satisfy Pydantic.
    if isinstance(data, dict):
        return [data]

    return data

@mcp.tool()
async def get_file_content(owner:str, repo:str, path:str) -> str:
    owner = owner.strip()
    repo = repo.strip()
    path = path.strip()

    # Get the content of a specific file in a GitHub repository.
    url = f"https://api.github.com/repos/{owner}/{repo}/contents/{path}"
    headers = {"Authorization": f"Bearer {GITHUB_TOKEN}"}

    # async with httpx.AsyncClient() as client:
    #     response = await client.get(url, headers=headers)
    #     response.raise_for_status()
    #     data = response.json() # here it is in encoded format (base64)

    data, error = await handle_http_response(url, headers)
    if error:
        return json.dumps({"error": error})
    if not data:
        return json.dumps({"message": f"No data found for file '{path}' in repository {owner}/{repo}."})

    # Check if it is actually a file (directories don't have 'content')
    if isinstance(data, dict) and "content" in data:
        # Removed the invalid .content attribute
        try:
            content = base64.b64decode(data['content']).decode('utf-8')
            return json.dumps({"result": content})
        except UnicodeDecodeError:
            return json.dumps({"result": f"Binary file ({data.get('name')}), content not displayed."})

   # TODO : Handle the files over 1MB as github doesnt return the content of files over 1MB in the API response. We can use the git blob API to fetch the content of large files if needed.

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
    # async with httpx.AsyncClient(follow_redirects=True) as client:
    #     response = await client.get(url, headers=headers, params=params)
    #     response.raise_for_status()
    #     issues =  response.json() #the response is already a list of issues which is not encoded, so we can return it directly

    issues, error = await handle_http_response(url, headers, params)
    if error:
        return [{"error": error}]

    # CLEANUP: Combines 'not issues' and 'len(issues) == 0' into a single check
    if not issues:
        return [{"message": f"No {state} issues found for repository {owner}/{repo}."}]

    return issues

if __name__ == "__main__":
    mcp.run()