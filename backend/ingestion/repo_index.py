"""Bounded, reusable indexes for public GitHub repositories."""

import base64
import json
import os
import re
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import PurePosixPath
from time import monotonic
from urllib.parse import quote
from uuid import NAMESPACE_URL, uuid5

import httpx
from fastapi import HTTPException
from qdrant_client import AsyncQdrantClient, models
from qdrant_client.http.exceptions import UnexpectedResponse

COLLECTION = "reposense_public_minilm_v1"
MODEL = "sentence-transformers/all-minilm-l6-v2"
DIMENSIONS = 384
MAX_FILES = 24
MAX_CHUNKS = 100
SOURCE_EXTENSIONS = set(
    ".md .rst .txt .py .js .jsx .ts .tsx .go .rs .java .kt .c .h .cpp .hpp "
    ".cs .rb .php .swift .sql .html .css .vue .svelte .toml .yaml .yml .json .sh".split()
)
SKIPPED_DIRS = {"node_modules", "vendor", "dist", "build", "coverage", "generated"}
REPO_URL = re.compile(r"https://github\.com/([a-z0-9-]+)/([a-z0-9_.-]+)/?", re.I)


@lru_cache(maxsize=1)
def database():
    url, key = os.getenv("QDRANT_URL"), os.getenv("QDRANT_API_KEY")
    if not url or not key:
        raise RuntimeError("Qdrant Cloud credentials are missing.")
    return AsyncQdrantClient(url=url, api_key=key, cloud_inference=True, timeout=45)


def point_id(value):
    return str(uuid5(NAMESPACE_URL, f"reposense:{value}"))


async def create_snapshot_index(client):
    await client.create_payload_index(
        COLLECTION, field_name="snapshot", field_schema=models.PayloadSchemaType.KEYWORD, wait=True,
    )


async def read_index(repo):
    client = database()
    if not await client.collection_exists(COLLECTION):
        return None
    points = await client.retrieve(COLLECTION, ids=[point_id(repo.lower())], with_payload=True)
    return points[0].payload if points else None


def source_files(tree):
    for item in sorted(tree, key=lambda item: (
        not PurePosixPath(item["path"]).name.lower().startswith("readme"),
        item["path"].count("/"), item["path"],
    )):
        path = PurePosixPath(item["path"])
        if (
            item["type"] == "blob"
            and item["mode"] in {"100644", "100755"}
            and 0 < item.get("size", 0) <= 16_000
            and path.suffix.lower() in SOURCE_EXTENSIONS
            and not any(part.startswith(".") or part.lower() in SKIPPED_DIRS for part in path.parts)
            and path.name.lower() not in {"package-lock.json", "composer.lock"}
            and ".min." not in path.name.lower()
        ):
            yield item


def file_chunks(text):
    lines = text.splitlines()
    start = 0
    while start < len(lines):
        end = start + 1
        length = len(lines[start][:600])
        while end < len(lines) and length + len(lines[end]) + 1 <= 750:
            length += len(lines[end]) + 1
            end += 1
        chunk = "\n".join(lines[start:end])[:750]
        if chunk.strip():
            yield start + 1, end, chunk
        start = end


def github_client():
    headers = {"Accept": "application/vnd.github+json"}
    if token := os.getenv("GITHUB_TOKEN"):
        headers["Authorization"] = f"Bearer {token}"
    return httpx.AsyncClient(
        base_url="https://api.github.com", headers=headers, timeout=8, follow_redirects=True,
    )


async def github_json(client, path):
    response = await client.get(path)
    if response.status_code == 401 and "Authorization" in client.headers:
        # Public reads can continue if a formerly valid token expired.
        client.headers.pop("Authorization")
        response = await client.get(path)
    response.raise_for_status()
    return response.json()


async def import_repo(url, refresh=False, available_at=0.0):
    match = REPO_URL.fullmatch(url.strip())
    if not match or match[2] in {".", ".."}:
        raise ValueError("Enter a public GitHub repo URL, such as https://github.com/owner/repo.")

    requested = f"{match[1]}/{match[2].removesuffix('.git')}"
    if not refresh and (existing := await read_index(requested)):
        return existing, True

    async with github_client() as github:
        repo = await github_json(github, f"/repos/{requested}")
        if repo["private"] or repo["visibility"] != "public":
            raise ValueError("RepoSense only indexes public repositories.")

        name = repo["full_name"]
        existing = await read_index(name)
        if existing and not refresh:
            return existing, True
        base = f"/repos/{name}"
        branch = quote(repo["default_branch"], safe="")
        commit = await github_json(github, f"{base}/commits/{branch}")
        revision = commit["sha"]
        if existing and existing["revision"] == revision:
            return existing, True

        if monotonic() < available_at:
            raise HTTPException(429, "New imports are cooling down. Try again shortly.")

        tree_sha = commit["commit"]["tree"]["sha"]
        tree = await github_json(github, f"{base}/git/trees/{tree_sha}?recursive=1")
        snapshot = f"{name.lower()}@{revision}"
        points = []
        files = 0
        candidates = list(source_files(tree["tree"]))
        for file in candidates[:MAX_FILES]:
            blob = await github_json(github, f"{base}/git/blobs/{file['sha']}")
            text = base64.b64decode(blob["content"]).decode("utf-8", errors="replace")
            path = file["path"]
            for first, last, chunk in file_chunks(text):
                points.append(models.PointStruct(
                    id=point_id(f"{snapshot}:{path}:{first}"),
                    vector=models.Document(text=f"{path}\n{chunk}", model=MODEL),
                    payload={
                        "snapshot": snapshot, "path": path, "chunk": chunk,
                        "url": f"https://github.com/{name}/blob/{revision}/{quote(path)}#L{first}-L{last}",
                    },
                ))
                if len(points) == MAX_CHUNKS:
                    break
            files += 1
            if len(points) == MAX_CHUNKS:
                break

    if not points:
        raise ValueError("No supported source files or documentation were found.")

    client = database()
    if not await client.collection_exists(COLLECTION):
        await client.create_collection(
            COLLECTION, vectors_config=models.VectorParams(size=DIMENSIONS, distance=models.Distance.COSINE),
        )
        await create_snapshot_index(client)
    for offset in range(0, len(points), 16):
        await client.upsert(COLLECTION, points=points[offset:offset + 16], wait=True)

    # Publish only after all chunks are searchable. Previous snapshots remain usable during refresh.
    index = {
        "repo": name, "revision": revision, "snapshot": snapshot, "files": files,
        "indexed_at": datetime.now(timezone.utc).isoformat(),
        "limited": tree["truncated"] or files < len(candidates) or len(points) == MAX_CHUNKS,
    }
    await client.upsert(COLLECTION, points=[models.PointStruct(
        id=point_id(name.lower()), vector=[1.0] + [0.0] * (DIMENSIONS - 1), payload=index,
    )], wait=True)
    return index, False


async def search_index(snapshot, question, *, limit=5):
    client = database()
    repo, _, _ = snapshot.rpartition("@")
    options = {
        "query": models.Document(text=question, model=MODEL),
        "query_filter": models.Filter(
            must=[models.FieldCondition(key="snapshot", match=models.MatchValue(value=snapshot))],
            must_not=[models.HasIdCondition(has_id=[point_id(repo)])],
        ),
        "limit": limit,
        "with_payload": True,
    }
    try:
        result = await client.query_points(COLLECTION, **options)
    except UnexpectedResponse as exc:
        # Collections created before the payload index was added can be repaired in place.
        if exc.status_code != 400:
            raise
        try:
            error = json.loads(exc.content)["status"]["error"]
        except (ValueError, KeyError, TypeError):
            raise exc from None
        if 'Index required but not found for "snapshot"' not in error:
            raise
        await create_snapshot_index(client)
        result = await client.query_points(COLLECTION, **options)
    return result.points
