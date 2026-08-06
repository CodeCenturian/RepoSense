import asyncio
from search_server import search_repo_knowledge

async def main():
    result = await search_repo_knowledge("What is the purpose of RepoSense?")
    print(result)

asyncio.run(main())