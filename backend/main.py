import json
from contextlib import asynccontextmanager
from typing import List

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse

# Import the graph builder from your existing agents directory
from agents.graph_agent import build_graph


# ============================================================================
# 1. LIFESPAN MANAGEMENT (Build Graph ONCE at Startup)
# ============================================================================
graph_instance = None

@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    FastAPI Lifespan Context Manager.
    Builds the LangGraph workflow and database connections once at startup.
    """
    global graph_instance
    print("🚀 Initializing LangGraph agent and external connections...")
    graph_instance = await build_graph()
    print("✅ LangGraph agent successfully compiled and ready for requests!")

    yield  # The app runs while paused here

    print("🛑 Shutting down RepoSense API...")


# ============================================================================
# 2. FASTAPI APP & CORS CONFIGURATION
# ============================================================================
app = FastAPI(
    title="RepoSense API",
    description="Backend SSE Streaming API for RepoSense Codebase Intelligence Agent",
    version="1.0.0",
    lifespan=lifespan
)

# CORS Setup: Allows Next.js frontend (localhost:3000) to communicate with FastAPI.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ============================================================================
# 3. REQUEST SCHEMAS & HELPER FUNCTIONS
# ============================================================================
class Message(BaseModel):
    role: str
    content: str

class QueryRequest(BaseModel):
    messages: List[Message]

def extract_text(content) -> str:
    """
    Safely extracts string content from LLM model stream chunks.
    Ensures that whether the LLM sends a string or a list of dicts, it parses cleanly.
    """
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            block.get("text", "") for block in content if isinstance(block, dict)
        )
    return ""


# ============================================================================
# 4. HEALTH CHECK ENDPOINT
# ============================================================================
@app.get("/health")
async def health_check():
    return {"status": "ok", "service": "RepoSense API"}


# ============================================================================
# 5. SERVER-SENT EVENTS (SSE) STREAMING ENDPOINT
# ============================================================================
@app.post("/api/chat/stream")
async def stream_agent_execution(request: QueryRequest):
    """
    Streams live reasoning steps, tool calls, and final text tokens to the client.
    """
    if not request.messages:
        raise HTTPException(status_code=400, detail="Messages cannot be empty.")

    async def event_generator():
        last_node = None
        skip_citation = False  # Track if we are currently inside a citation block

        try:
            initial_state = {
                "messages": [{"role": msg.role, "content": msg.content} for msg in request.messages],
                "draft_answer": "",
                "final_answer": ""
            }

            # Emit initial connection status
            yield {
                "event": "status",
                "data": json.dumps({"type": "init", "message": "Agent stream initialized..."})
            }

            async for event in graph_instance.astream_events(initial_state, version="v2"):
                kind = event["event"]
                node_name = event.get("metadata", {}).get("langgraph_node")

                # EVENT 1: Agent Node Execution Started
                if kind == "on_chain_start" and node_name in ["researcher", "analyst", "fact_checker"]:
                    # Dedupe consecutive identical node_start events
                    if node_name == last_node:
                        continue
                    last_node = node_name

                    yield {
                        "event": "node_start",
                        "data": json.dumps({
                            "type": "node_start",
                            "node": node_name
                        })
                    }

                # EVENT 2: External Tool Call Started
                elif kind == "on_tool_start":
                    yield {
                        "event": "tool_start",
                        "data": json.dumps({
                            "type": "tool_start",
                            "tool": event["name"],
                            "input": event.get("data", {}).get("input")
                        })
                    }

                # EVENT 3: External Tool Call Finished
                elif kind == "on_tool_end":
                    yield {
                        "event": "tool_end",
                        "data": json.dumps({
                            "type": "tool_end",
                            "tool": event["name"]
                        })
                    }

                # EVENT 4: LLM Token Streaming
                elif kind == "on_chat_model_stream":
                    if node_name != "fact_checker":
                        continue

                    raw_content = event["data"]["chunk"].content
                    text = extract_text(raw_content)

                    if text:
                        # --- Stateful Citation Filtering ---
                        # If we see an opening bracket, turn ON the filter and cut off text after it
                        if '【' in text or '\u3010' in text:
                            skip_citation = True
                            text = text.split('【')[0].split('\u3010')[0]

                        if skip_citation:
                            # If we see a closing bracket, turn OFF the filter and keep text after it
                            if '】' in text or '\u3011' in text:
                                skip_citation = False
                                parts = text.split('】') if '】' in text else text.split('\u3011')
                                text = parts[1] if len(parts) > 1 else ""
                            else:
                                # Inside the citation, swallow the UUID chunks
                                text = ""

                        if text:
                            yield {
                                "event": "token",
                                # ensure_ascii=False makes quotes/hyphens readable in terminal
                                "data": json.dumps({
                                    "type": "token",
                                    "content": text
                                }, ensure_ascii=False)
                            }

            # Emit completion event
            yield {
                "event": "done",
                "data": json.dumps({"type": "done", "message": "Execution complete"})
            }

        except Exception as e:
            yield {
                "event": "error",
                "data": json.dumps({"type": "error", "message": str(e)})
            }

    # X-Accel-Buffering: no prevents proxy servers from delaying the stream
    return EventSourceResponse(
        event_generator(),
        headers={"X-Accel-Buffering": "no"}
    )


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)