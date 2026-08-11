import json
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse

# Import the graph builder from your existing agents directory
from agents.graph_agent import build_graph


# ============================================================================
# 1. LIFESPAN MANAGEMENT (Build Graph ONCE at Startup)
# ============================================================================
# Global variable to store the initialized LangGraph instance across the app lifecycle.
graph_instance = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    FastAPI Lifespan Context Manager.

    WHY THIS MATTERS:
    Connecting to Qdrant, GitHub MCP servers, and compiling the LangGraph workflow
    is computationally expensive. By building the graph once when the app boots,
    we avoid re-compiling the graph on every single HTTP user request.
    """
    global graph_instance
    print("🚀 Initializing LangGraph agent and external connections...")
    graph_instance = await build_graph()
    print("✅ LangGraph agent successfully compiled and ready for requests!")

    yield  # The app runs while paused here

    # Cleanup logic (if any) when the server shuts down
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

# CORS (Cross-Origin Resource Sharing) Setup:
# Allows your Next.js frontend (running on http://localhost:3000) to communicate with FastAPI.
# NOTE: Browsers REJECT 'allow_origins=["*"]' when 'allow_credentials=True',
# so we explicitly specify localhost:3000.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],  # Add your production frontend domain here later
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ============================================================================
# 3. REQUEST SCHEMAS & HELPER FUNCTIONS
# ============================================================================
class QueryRequest(BaseModel):
    """Pydantic model validating incoming JSON request payloads."""
    question: str


def extract_text(content) -> str:
    """
    Safely extracts string content from LLM model stream chunks.

    WHY THIS MATTERS:
    Different LLM providers (e.g., Anthropic Claude vs OpenAI vs Groq) format
    streamed chunks differently. Sometimes chunk.content is a plain string,
    but other times it is a list of dictionary blocks (e.g., [{'type': 'text', 'text': 'Hello'}]).
    This helper ensures the frontend always gets a clean string.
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
    """Simple endpoint to verify the API server is up and running."""
    return {"status": "ok", "service": "RepoSense API"}


# ============================================================================
# 5. SERVER-SENT EVENTS (SSE) STREAMING ENDPOINT
# ============================================================================
@app.post("/api/chat/stream")
async def stream_agent_execution(request: QueryRequest):
    """
    Streams live reasoning steps, tool calls, and final text tokens to the client.

    USES POST METHOD:
    We use POST so the client can pass long user questions in the JSON body.
    On Days 17-18, the Next.js frontend will consume this endpoint using
    the '@microsoft/fetch-event-source' package.
    """
    if not request.question.strip():
        raise HTTPException(status_code=400, detail="Question cannot be empty.")

    async def event_generator():
        """
        Asynchronous generator function yielding formatted SSE dictionary blocks.
        """
        try:
            # Prepare the initial state dictionary expected by your LangGraph agent
            initial_state = {
                "messages": [{"role": "user", "content": request.question}],
                "draft_answer": "",
                "final_answer": ""
            }

            # Emit initial connection status to the frontend UI
            yield {
                "event": "status",
                "data": json.dumps({"type": "init", "message": "Agent stream initialized..."})
            }

            # Stream execution events directly from LangGraph using version="v2" of astream_events
            async for event in graph_instance.astream_events(initial_state, version="v2"):
                kind = event["event"]

                # Check for the specific LangGraph node name from metadata
                # (Prevents internal LangChain sub-chains from misfiring as main nodes)
                node_name = event.get("metadata", {}).get("langgraph_node")

                # EVENT 1: Agent Node Execution Started (e.g., researcher, analyst, fact_checker)
                if kind == "on_chain_start" and node_name in ["researcher", "analyst", "fact_checker"]:
                    yield {
                        "event": "node_start",
                        "data": json.dumps({
                            "type": "node_start",
                            "node": node_name
                        })
                    }

                # EVENT 2: External Tool Call Started (e.g., Qdrant search, GitHub API query)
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

                # EVENT 4: LLM Token Streaming (Real-time output generation)
                elif kind == "on_chat_model_stream":
                    raw_content = event["data"]["chunk"].content
                    text = extract_text(raw_content)
                    if text:
                        yield {
                            "event": "token",
                            "data": json.dumps({
                                "type": "token",
                                "content": text
                            })
                        }

            # Emit final completion event when the graph finishes processing
            yield {
                "event": "done",
                "data": json.dumps({"type": "done", "message": "Execution complete"})
            }

        except Exception as e:
            # Catch unexpected errors during graph execution and pass them gracefully to SSE
            yield {
                "event": "error",
                "data": json.dumps({"type": "error", "message": str(e)})
            }

    # Return the generator inside an EventSourceResponse wrapper
    # 'X-Accel-Buffering: no' tells reverse proxies (like Nginx, Render, Railway)
    # NOT to buffer responses, ensuring immediate chunk-by-chunk streaming to the user.
    return EventSourceResponse(
        event_generator(),
        headers={"X-Accel-Buffering": "no"}
    )


# ============================================================================
# 6. LOCAL SERVER RUNNER
# ============================================================================
if __name__ == "__main__":
    import uvicorn
    # Runs the server locally on http://0.0.0.0:8000 with auto-reload enabled for development
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)