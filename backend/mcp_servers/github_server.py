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

    # only keep the feilds useful for reasoning about the repo

    slim_data = {
        "full_name": data.get("full_name"),
        "description": data.get("description",""),
        "html_url": data.get("html_url"),
        "stargazers_count": data.get("stargazers_count",0),
        "open_issues_count": data.get("open_issues_count", 0),
        "default_branch": data.get("default_branch",""),
        "language": data.get("language",""),
        "topics": data.get("topics",[]),
    }

    return slim_data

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
        return [data] # Single file wrapped in the list for consistency

    slim_data = []
    for item in data:
        slim_data.append({
            "name": item.get("name"),
            "path": item.get("path"),
            "type": item.get("type"),
            "size": item.get("size"),
            "download_url": item.get("download_url"),
            "html_url": item.get("html_url")
        })

    return slim_data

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

            #TODO
            if(len(content) > 1500):
                content = content[:1500] + "\n\n[Content truncated, File too long]"
            return json.dumps({"result": content})
        except UnicodeDecodeError:
            return json.dumps({"result": f"Binary file ({data.get('name')}), content not displayed."})

   # TODO : Handle the files over 1MB as github doesnt return the content of files over 1MB in the API response. We can use the git blob API to fetch the content of large files if needed. -> RESOLVED

    # Safe fallback if the path was a directory instead of a file
    return json.dumps({"result": f"Path is a directory or missing content. Raw data: {data}"})


@mcp.tool()
async def list_issues(owner:str, repo:str, state:str = "open", limit:int=5) -> list:
    owner = owner.strip()
    repo = repo.strip()
    state = state.strip().lower()
    limit = min(10,int(limit))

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

    if not issues:
        return [{"result" : "NO issues found for this repo."}]

    # optimizing the length of the response

    slim_issues = []
    for issue in issues:
        # put the label names one by one in a list instead of the whole label object
        label_names = []
        for label in issue.get("labels", []):
            label_names.append(label["name"])

        body_text = ""
        #TODO -> the no of chars are varied
        if issue.get("body"):
            body_text = issue["body"][:200]

        slim_issues.append({
            "number": issue.get("number"),
            "title": issue.get("title"),
            "state": issue.get("state"),
            "body": body_text,
            "labels": label_names,
            "url": issue.get("html_url")
        })

    return slim_issues


if __name__ == "__main__":
    mcp.run()