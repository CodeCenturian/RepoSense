<div align="center">

# 🧭 RepoSense

### An AI agent that actually reads your repo before answering

*Multi-agent verification. Real MCP servers. Grounded answers, not guesses.*

[![Python](https://img.shields.io/badge/Python-3.13-3776AB?style=flat-square&logo=python&logoColor=white)](https://python.org)
[![LangGraph](https://img.shields.io/badge/LangGraph-Agent_Orchestration-1C3C3C?style=flat-square)](https://langchain-ai.github.io/langgraph/)
[![MCP](https://img.shields.io/badge/MCP-Model_Context_Protocol-000000?style=flat-square)](https://modelcontextprotocol.io)
[![Groq](https://img.shields.io/badge/Groq-gpt--oss--120b-F55036?style=flat-square)](https://groq.com)
[![Qdrant](https://img.shields.io/badge/Qdrant-Vector_Search-DC244C?style=flat-square&logo=qdrant&logoColor=white)](https://qdrant.tech)
[![Next.js](https://img.shields.io/badge/Next.js-15-000000?style=flat-square&logo=next.js&logoColor=white)](https://nextjs.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-SSE_Streaming-009688?style=flat-square&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)

[Report an issue](https://github.com/CodeCenturian/RepoSense/issues)

</div>

---

## 💡 Why this exists

Most "AI codebase assistant" projects are a single LLM call with some retrieved context stapled on. RepoSense is built around a different idea:

> **An agent should say "I don't know" when it genuinely doesn't know — and a second agent should be checking the first one's work before anything reaches you.**

## How the public demo works

Open a public GitHub repository, wait for indexing, then ask questions about
the snapshot. The Researcher routes code questions to Qdrant and supported
live GitHub questions to MCP. The Analyst drafts an answer and the Fact-checker
checks it against the retrieved evidence. The browser streams stage updates and
shows links to the source lines behind the answer.

## Run locally

Copy your Qdrant Cloud endpoint and Database API key into the root `.env` as
`QDRANT_URL` and `QDRANT_API_KEY`. Enable Qdrant Cloud Inference and set
`GROQ_API_KEY`. A read-only `GITHUB_TOKEN` gives GitHub imports a higher quota.

From the root, start the API in one terminal and the frontend in another.

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn main:app --reload --port 8000
```

```bash
cd frontend
npm ci
npm run dev
```

Open http://localhost:3000.

## Public demo

The current browser uses the public repo import and chat endpoints. Paste a public
GitHub repository URL, open its index, and ask questions. Imports cover up to
24 source or documentation files and 100 chunks. Opening the same repo reuses
its latest published index. **Refresh index** checks for a newer default-branch
commit. The API publishes the refreshed index only after all chunks are written.

### Backend on Render

Enable Cloud Inference on a Qdrant Cloud cluster. Set these server environment
variables on a Render Free web service with the root directory `backend`.

| Variable | Value |
| --- | --- |
| `QDRANT_URL` | Qdrant Cloud cluster endpoint |
| `QDRANT_API_KEY` | Database key with collection read/write access |
| `GROQ_API_KEY` | Groq API key |
| `GITHUB_TOKEN` | Optional GitHub token for higher API limits |
| `FRONTEND_ORIGINS` | Comma-separated frontend origins |
| `GROQ_MODEL` | Optional override for `openai/gpt-oss-120b` |

- Build command `pip install -r requirements.txt`
- Start command `uvicorn main:app --host 0.0.0.0 --port $PORT`
- Health check path `/health`

Use a single API worker for this demo. Import coordination, the answer cache,
and the 60-call rolling daily model budget live in the API process and reset on
restart. Completed indexes persist in Qdrant. The chat streams activity from
the Researcher, Analyst, and Fact-checker, then delivers the checked answer.
Live star and fork counts and recent open issues use GitHub MCP without model
calls. An uncached code question uses a draft and a verification call when
evidence is available. If the check cannot produce a cited answer, the
Fact-checker can search for more excerpts and review the evidence independently
before returning a fallback. The
original local graph and eval scripts use their own development
dependencies.

### Frontend on Cloudflare

Set the root directory to `frontend`, build command to `npm run build`,
and static assets directory to `out`. For a Workers deployment, set
`NEXT_PUBLIC_API_URL` under **Build variables** to the Render service origin
(for example, `https://your-service.onrender.com`), then rebuild and redeploy.
Next.js embeds that value in the browser bundle during the build.

Set `FRONTEND_ORIGINS` on Render to the exact Cloudflare site origin, with
no trailing slash. For this project's Workers deployment, use
`https://reposense.ashutoshprojects.workers.dev`. If you use Pages or a custom
domain, add its origin to the comma-separated list too.

If opening a repo fails, check that the backend's `/health` endpoint returns
the RepoSense API health response. Then check the browser's network panel for
the `OPTIONS /api/repos` request. Its response should have an
`Access-Control-Allow-Origin` header matching the deployed frontend origin.

To prepare the sample repos, open Baskit and Low-latency-Order-Book-Engine once
from the deployed site. Verify a live question and source link, then reopen the
same repo in another browser session to confirm the index is reused.
If a code question returns excerpts with the “couldn’t verify” message,
check the backend logs for Groq errors or the daily model call limit.

## Testing the public chat

Run the regression suite from the repository root. It uses the real API routes
and graph with mocked GitHub, Qdrant, and Groq responses, so it runs without
provider credentials or token usage.

```bash
cd backend
.venv/bin/python -m unittest discover -s tests -v
```

For the live benchmark, run the API and open Baskit and
Low-latency-Order-Book-Engine once. From the repository root, run:

```bash
backend/.venv/bin/python eval/run_public_chat_eval.py --output /tmp/reposense-eval.json
```

The benchmark reports required answer concepts, citation integrity, supporting
evidence, abstention, and live counts separately. For cited code, it fetches
the exact GitHub revision and compares the returned excerpt with the cited
lines. It checks required concepts and evidence for the included questions.
A passing case is a result for that fixture and run. Model output, repository
snapshots, and provider limits can affect later runs. Median answer time
includes the local API and its upstream calls. Repeated runs can hit the
checked-answer cache.

The older `eval/run_eval.py` exercises the legacy graph and produces a separate
report. Use the public chat results for claims about the current browser app.

## Retrieval isolation in the original workflow

Vector similarity search always returns its *closest* matches — even when none of them are actually relevant. Early on, this caused the Fact Checker to see irrelevant chunks from an unrelated repo and conclude an honest "I don't know" must be wrong, then confidently fabricate an answer instead.

**Fix:** added a similarity score threshold to the search tool, so it explicitly returns "no relevant results" instead of always handing back its top-k matches regardless of quality. The kind of failure mode that's easy to miss until you actually test edge cases.

## Roadmap

- [x] On-demand ingestion for repos not yet indexed
- [ ] Linter/static-analysis MCP server — validate suggested fixes, not just describe them
- [ ] Multi-repo comparison queries

---

<div align="center">

Built by [Ashutosh Kumar Vishwakarma](https://github.com/CodeCenturian)

</div>
