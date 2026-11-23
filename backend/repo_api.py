"""Public repository import and source-grounded chat endpoints."""

import logging
import json
from collections import OrderedDict, deque
from threading import BoundedSemaphore, Lock
from time import monotonic
from typing import Literal

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from sse_starlette.sse import EventSourceResponse

from agents.repo_workflow import build_workflow, live_intent
from ingestion.repo_index import import_repo, read_index

router = APIRouter(prefix="/api")
logger = logging.getLogger(__name__)
import_slot = Lock()
chat_slots = BoundedSemaphore(3)
cache_lock = Lock()
answers = OrderedDict()
next_import = 0.0
generation_times = deque()


def generation_available():
    now = monotonic()
    with cache_lock:
        while generation_times and now - generation_times[0] >= 86400:
            generation_times.popleft()
        if len(generation_times) >= 60:
            return False
        generation_times.append(now)
        return True


class RepoRequest(BaseModel):
    url: str = Field(max_length=250)
    refresh: bool = False


class Message(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=1600)


class RepoQuestion(BaseModel):
    repo: str = Field(pattern=r"^[a-zA-Z0-9-]+/[a-zA-Z0-9_.-]+$", max_length=240)
    messages: list[Message] = Field(min_length=1, max_length=5)


@router.post("/repos")
async def open_repo(request: RepoRequest):
    global next_import
    if not import_slot.acquire(blocking=False):
        raise HTTPException(429, "Another repository is being indexed. Try again shortly.")
    try:
        index, reused = await import_repo(request.url, request.refresh, next_import)
        if not reused:
            next_import = monotonic() + 15
        return {**index, "reused": reused}
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        logger.warning("GitHub import request failed with HTTP %s at %s", status, exc.request.url.path)
        if status in {404, 409}:
            raise HTTPException(404, "Repository is missing, private, or empty.") from exc
        if status == 401:
            raise HTTPException(503, "GitHub rejected authentication. Check the server's GITHUB_TOKEN.") from exc
        if status == 429 or (status == 403 and (
            exc.response.headers.get("x-ratelimit-remaining") == "0" or "retry-after" in exc.response.headers
        )):
            retry_after = exc.response.headers.get("retry-after")
            headers = {"Retry-After": retry_after} if retry_after else None
            raise HTTPException(429, "GitHub's API rate limit was reached. Try again later.", headers=headers) from exc
        if status == 403:
            raise HTTPException(503, "GitHub denied the import (HTTP 403). Check token access or try again later.") from exc
        raise HTTPException(503, f"GitHub returned HTTP {status} during import. Try again shortly.") from exc
    except httpx.RequestError as exc:
        logger.warning("Repository import request failed: %s", type(exc).__name__)
        message = "GitHub could not be reached. Check the backend's network connection."
        if exc.request.url.host != "api.github.com":
            message = "The index service could not be reached. Check the Qdrant endpoint and cluster status."
        raise HTTPException(503, message) from exc
    except HTTPException:
        raise
    except Exception:
        logger.exception("Repository import failed")
        raise HTTPException(503, "Repository indexing is temporarily unavailable. Try again shortly.")
    finally:
        import_slot.release()


workflow = build_workflow(generation_available)


async def query_events(request: RepoQuestion):
    last = request.messages[-1]
    if last.role != "user" or not last.content.strip():
        raise HTTPException(400, "Enter a question.")
    if not chat_slots.acquire(blocking=False):
        raise HTTPException(429, "Live chat is busy. Try again shortly.")
    try:
        index = await read_index(request.repo)
        if not index:
            raise HTTPException(404, "Open and index this repository first.")
        history = [(message.role, message.content.strip()) for message in request.messages]
        key = (index["snapshot"], tuple(history))
        if not any(live_intent(last.content)):
            with cache_lock:
                cached = answers.get(key)
                if cached:
                    answers.move_to_end(key)
            if cached:
                yield {"type": "node_start", "node": "Cache", "message": "Reusing a previously checked answer"}
                yield {"type": "answer", **cached}
                return

        async for mode, chunk in workflow.astream(
            {"repo": index["repo"], "snapshot": index["snapshot"], "history": history},
            stream_mode=["custom", "updates"],
        ):
            if mode == "custom":
                yield chunk
            elif "fact_checker" in chunk:
                result = chunk["fact_checker"]["result"]
                if result.pop("cacheable", False):
                    with cache_lock:
                        answers[key] = result
                        if len(answers) > 128:
                            answers.popitem(last=False)
                yield {"type": "answer", **result}
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Repository question failed")
        raise HTTPException(503, "Live repository Q&A is temporarily unavailable.") from exc
    finally:
        chat_slots.release()


@router.post("/repos/chat")
async def ask_repo(request: RepoQuestion):
    answer = None
    async for event in query_events(request):
        if event["type"] == "answer":
            answer = {key: value for key, value in event.items() if key != "type"}
    if answer is None:
        raise HTTPException(503, "No answer was returned.")
    return answer


@router.post("/repos/chat/stream")
async def stream_repo(request: RepoQuestion):
    async def events():
        try:
            async for event in query_events(request):
                yield {"event": event["type"], "data": json.dumps(event, ensure_ascii=False)}
        except HTTPException as exc:
            yield {"event": "error", "data": json.dumps({"message": exc.detail})}

    return EventSourceResponse(events(), headers={"X-Accel-Buffering": "no"})
