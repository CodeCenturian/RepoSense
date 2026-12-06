import json
import unittest
from collections import OrderedDict
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import httpx

import main
import repo_api
from agents import repo_workflow
from main import app

REPO = "acme/demo"
SHA = "1" * 40
SNAPSHOT = f"{REPO}@{SHA}"
SOURCE = {
    "path": "auth.py",
    "url": f"https://github.com/{REPO}/blob/{SHA}/auth.py#L3-L4",
    "chunk": "token = request.cookies['accessToken']\nreturn jwt.verify(token, ACCESS_SECRET)",
}
QUESTION = "How is the access token verified?"
DRAFT = "The middleware reads the accessToken cookie and verifies it with jwt.verify [1]."
STAGES = ["Researcher", "Analyst", "Fact-checker"]


def completion(text, finish_reason="stop"):
    return SimpleNamespace(choices=[SimpleNamespace(
        message=SimpleNamespace(content=text), finish_reason=finish_reason,
    )])


class PublicChatTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.search = AsyncMock(return_value=[SimpleNamespace(payload=SOURCE)])
        self.complete = AsyncMock(side_effect=[
            completion(DRAFT),
            completion(json.dumps({"answer": DRAFT})),
        ])

        @asynccontextmanager
        async def groq(**_):
            yield SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=self.complete)))

        self.budget = Mock(return_value=True)
        self.index = AsyncMock(return_value={"repo": REPO, "snapshot": SNAPSHOT})
        for patcher in (
            patch.dict("os.environ", {"GROQ_MODEL": repo_workflow.DEFAULT_MODEL}),
            patch.object(repo_api, "read_index", self.index),
            patch.object(repo_api, "answers", OrderedDict()),
            patch.object(repo_api, "workflow", repo_workflow.build_workflow(self.budget)),
            patch.object(repo_workflow, "search_index", self.search),
            patch.object(repo_workflow, "AsyncGroq", groq),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    async def chat(self, question=QUESTION, path="/api/repos/chat/stream"):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(path, json={
                "repo": REPO, "messages": [{"role": "user", "content": question}],
            })
        self.assertEqual(response.status_code, 200)
        if path.endswith("/stream"):
            return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
        return response.json()

    async def test_streams_all_nodes_before_returning_verified_citations(self):
        events = await self.chat()
        self.assertEqual([event["node"] for event in events[:-1]], STAGES)
        self.assertEqual(events[-1]["type"], "answer")
        self.assertEqual(events[-1]["sources"][0]["url"], SOURCE["url"])
        self.assertIn("jwt.verify", events[-1]["answer"])
        self.search.assert_awaited_once()
        self.assertEqual(self.search.call_args.args[0], SNAPSHOT)
        self.assertEqual(self.complete.await_count, 2)
        self.assertEqual(self.complete.call_args.kwargs["response_format"], repo_workflow.CHECKED_ANSWER_FORMAT)

    async def test_json_endpoint_reuses_verified_answer_without_model_calls(self):
        first = (await self.chat())[-1]
        second = await self.chat(path="/api/repos/chat")
        self.assertEqual(second, {"answer": first["answer"], "sources": first["sources"]})
        self.assertEqual(self.complete.await_count, 2)
        self.search.assert_awaited_once()

    async def test_fact_checker_withholds_a_draft_rejected_by_verifier(self):
        self.complete.side_effect = [
            completion("Baskit stores tokens in plaintext. [1]"),
            completion('{"answer": "INSUFFICIENT"}'),
            completion('{"answer": "INSUFFICIENT"}'),
        ]
        answer = (await self.chat())[-1]
        self.assertNotIn("plaintext", answer["answer"])
        self.assertIn("couldn’t verify", answer["answer"])
        self.assertEqual(answer["sources"][0]["snippet"], SOURCE["chunk"])
        self.assertFalse(repo_api.answers)

    async def test_out_of_range_citation_in_checked_answer_is_rejected(self):
        invalid_answer = completion('{"answer": "A real citation [1] plus a fabricated citation [9]."}')
        self.complete.side_effect = [
            completion(DRAFT),
            invalid_answer,
            invalid_answer,
        ]
        answer = (await self.chat())[-1]
        self.assertIn("couldn’t verify", answer["answer"])
        self.assertFalse(repo_api.answers)

    async def test_fact_checker_uses_other_excerpts_to_salvage_partial_answer(self):
        docs = {**SOURCE, "path": "README.md", "chunk": "Start the backend with npm run dev."}
        config = {**SOURCE, "path": "package.json", "chunk": '{"scripts": {"dev": "node app.js"}}'}
        self.search.return_value = [SimpleNamespace(payload=source) for source in (docs, config)]
        revised = "Run `npm run dev` [1]. The script starts `app.js` [2]."
        self.complete.side_effect = [
            completion("Run `npm run dev`. The server listens on port 3000 [1]."),
            completion(json.dumps({"answer": revised})),
        ]
        answer = (await self.chat("Where does the app start?"))[-1]
        self.assertEqual(answer["answer"], revised)
        verifier_prompt = self.complete.call_args.kwargs["messages"][-1]["content"]
        self.assertIn("Where does the app start?", verifier_prompt)
        self.assertIn(f"[2] package.json\n{config['chunk']}", verifier_prompt)
        self.assertEqual(self.complete.await_count, 2)

    async def test_independent_review_finds_additional_evidence_on_first_request(self):
        documentation = {
            "path": "README.md",
            "url": f"https://github.com/{REPO}/blob/{SHA}/README.md#L8-L8",
            "chunk": "Start the backend with pnpm dev.",
        }
        self.search.side_effect = [
            [SimpleNamespace(payload=SOURCE)],
            [SimpleNamespace(payload=SOURCE), SimpleNamespace(payload=documentation)],
        ]
        checked_answer = "Run `pnpm dev` to start the backend [2]."
        self.complete.side_effect = [
            completion("INSUFFICIENT"),
            completion('{"answer": "INSUFFICIENT"}'),
            completion(json.dumps({"answer": checked_answer})),
        ]
        question = "How do I start the backend?"
        answer = (await self.chat(question))[-1]
        self.assertEqual(answer["answer"], checked_answer)
        self.assertEqual([source["url"] for source in answer["sources"]], [SOURCE["url"], documentation["url"]])
        self.search.assert_awaited_with(SNAPSHOT, question, limit=10)
        self.assertEqual(self.complete.await_count, 3)
        final_prompt = self.complete.call_args.kwargs["messages"][-1]["content"]
        self.assertIn(f"[2] README.md\n{documentation['chunk']}", final_prompt)
        self.assertNotIn("INSUFFICIENT", final_prompt)

    async def test_truncated_verification_recovers_before_returning_an_answer(self):
        self.complete.side_effect = [
            completion("The middleware verifies the token with jwt.verify [1]."),
            completion(json.dumps({"answer": DRAFT}), finish_reason="length"),
            completion(json.dumps({"answer": DRAFT})),
        ]
        with self.assertLogs(repo_workflow.logger, level="WARNING") as logs:
            answer = (await self.chat())[-1]
        self.assertEqual(answer["answer"], DRAFT)
        self.assertEqual(answer["sources"][0]["url"], SOURCE["url"])
        self.assertIn("completion limit during answer verification", logs.output[0])

    async def test_empty_draft_can_be_recovered_using_the_initial_sources(self):
        self.complete.side_effect = [completion(None), completion(json.dumps({"answer": DRAFT}))]
        answer = (await self.chat())[-1]
        self.assertEqual(answer["answer"], DRAFT)
        self.search.assert_awaited_once()

    async def test_custom_model_can_return_plain_text_answer(self):
        self.complete.side_effect = [completion(DRAFT), completion(DRAFT)]
        with patch.dict("os.environ", {"GROQ_MODEL": "custom-model"}):
            answer = (await self.chat())[-1]
        self.assertIn("jwt.verify", answer["answer"])
        self.assertNotIn("response_format", self.complete.call_args.kwargs)

    async def test_missing_evidence_skips_model_authorship(self):
        self.search.return_value = []
        events = await self.chat()
        self.assertEqual([event["node"] for event in events[:-1]], STAGES)
        self.assertIn("couldn’t find source material", events[-1]["answer"])
        self.assertEqual(events[-1]["sources"], [])
        self.complete.assert_not_awaited()

    async def test_model_budget_exhaustion_still_returns_sources(self):
        self.budget.return_value = False
        answer = (await self.chat())[-1]
        self.assertIn("couldn’t verify", answer["answer"])
        self.assertEqual(answer["sources"][0]["url"], SOURCE["url"])
        self.complete.assert_not_awaited()
        self.assertFalse(repo_api.answers)

    async def test_live_counts_call_github_mcp_and_stay_fresh(self):
        session = SimpleNamespace(initialize=AsyncMock(), call_tool=AsyncMock(side_effect=[
            SimpleNamespace(isError=False, structuredContent={"private": False, "stargazers_count": 14, "forks_count": 2}),
            SimpleNamespace(isError=False, structuredContent={"private": False, "stargazers_count": 15, "forks_count": 2}),
        ]))

        @asynccontextmanager
        async def client(_):
            yield object(), object()

        @asynccontextmanager
        async def session_context(*_):
            yield session

        with patch.object(repo_workflow, "stdio_client", client), patch.object(repo_workflow, "ClientSession", session_context):
            first = await self.chat("What is the star count and how many forks are there?")
            second = await self.chat("What is the star count and how many forks are there?")
        self.assertEqual([event["node"] for event in first[:-1]], STAGES)
        self.assertIn("**14** stars and **2** forks", first[-1]["answer"])
        self.assertIn("**15** stars", second[-1]["answer"])
        self.assertEqual(second[-1]["sources"][0]["url"], f"https://github.com/{REPO}")
        self.assertEqual(session.call_tool.await_count, 2)
        session.call_tool.assert_awaited_with("get_repo_info", {"owner": "acme", "repo": "demo"})
        self.complete.assert_not_awaited()
        self.search.assert_not_awaited()

    async def test_mcp_open_issue_text_blocks_keep_all_results(self):
        issues = [{"number": 1, "title": "First"}, {"number": 2, "title": "Second"}]
        session = SimpleNamespace(call_tool=AsyncMock(return_value=SimpleNamespace(
            isError=False, structuredContent=None,
            content=[SimpleNamespace(text=json.dumps(issue)) for issue in issues],
        )))
        self.assertEqual(await repo_workflow.github_tool(session, "list_issues"), issues)

    async def test_unknown_index_returns_error_event_without_search(self):
        self.index.return_value = None
        events = await self.chat()
        self.assertEqual(events, [{"message": "Open and index this repository first."}])
        self.search.assert_not_awaited()


class LegacyEndpointTests(unittest.IsolatedAsyncioTestCase):
    async def test_legacy_endpoint_still_emits_node_events_and_answer_tokens(self):
        async def events(*_, **__):
            for node in ("researcher", "analyst", "fact_checker"):
                yield {"event": "on_chain_start", "metadata": {"langgraph_node": node}}
            yield {
                "event": "on_chat_model_stream", "metadata": {"langgraph_node": "fact_checker"},
                "data": {"chunk": SimpleNamespace(content="Legacy answer")},
            }

        legacy_graph = AsyncMock(return_value=SimpleNamespace(astream_events=events))
        transport = httpx.ASGITransport(app=app)
        with patch.object(main, "legacy_graph", legacy_graph):
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                response = await client.post("/api/chat/stream", json={
                    "messages": [{"role": "user", "content": QUESTION}],
                })
        self.assertEqual(response.status_code, 200)
        stream = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
        self.assertEqual(
            [event["node"] for event in stream if event["type"] == "node_start"],
            ["researcher", "analyst", "fact_checker"],
        )
        self.assertIn({"type": "token", "content": "Legacy answer"}, stream)
        self.assertEqual(stream[-1]["type"], "done")
