import json
import unittest
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from qdrant_client.http.exceptions import UnexpectedResponse

from ingestion import repo_index


class RepositoryIndexTests(unittest.IsolatedAsyncioTestCase):
    async def test_existing_repo_reuses_index_without_fetching_or_embedding(self):
        existing = {"repo": "acme/demo", "snapshot": "acme/demo@first"}
        with (
            patch.object(repo_index, "read_index", AsyncMock(return_value=existing)),
            patch.object(repo_index, "github_client") as github,
            patch.object(repo_index, "database") as database,
        ):
            index, reused = await repo_index.import_repo("https://github.com/acme/demo")
        self.assertEqual(index, existing)
        self.assertTrue(reused)
        github.assert_not_called()
        database.assert_not_called()

    async def test_import_publishes_commit_and_line_citations_after_chunk_writes(self):
        data = [
            {"private": False, "visibility": "public", "full_name": "acme/demo", "default_branch": "main"},
            {"sha": "abc123", "commit": {"tree": {"sha": "tree"}}},
            {"truncated": False, "tree": [
                {"type": "blob", "mode": "100644", "size": 9, "path": "src/app.py", "sha": "file"}
            ]},
            {"content": "cHJpbnQoMSkK"},
        ]

        @asynccontextmanager
        async def github():
            yield object()

        store = SimpleNamespace(
            collection_exists=AsyncMock(return_value=False), create_collection=AsyncMock(),
            create_payload_index=AsyncMock(), upsert=AsyncMock(),
        )
        with (
            patch.object(repo_index, "read_index", AsyncMock(return_value=None)),
            patch.object(repo_index, "github_client", github),
            patch.object(repo_index, "github_json", AsyncMock(side_effect=data)),
            patch.object(repo_index, "database", return_value=store),
        ):
            index, reused = await repo_index.import_repo("https://github.com/acme/demo")
        self.assertFalse(reused)
        self.assertEqual(index["snapshot"], "acme/demo@abc123")
        store.create_payload_index.assert_awaited_once()
        chunk_write, marker_write = store.upsert.await_args_list
        self.assertEqual(chunk_write.kwargs["points"][0].payload["url"],
                         "https://github.com/acme/demo/blob/abc123/src/app.py#L1-L1")
        self.assertEqual(marker_write.kwargs["points"][0].payload, index)

    async def test_older_collection_gets_snapshot_index_and_search_remains_scoped(self):
        error = UnexpectedResponse(
            400, "Bad Request",
            json.dumps({"status": {"error": 'Index required but not found for "snapshot"'}}).encode(),
            {},
        )
        store = SimpleNamespace(
            query_points=AsyncMock(side_effect=[error, SimpleNamespace(points=[])]),
            create_payload_index=AsyncMock(),
        )
        with patch.object(repo_index, "database", return_value=store):
            await repo_index.search_index("acme/demo@abc123", "token")
        store.create_payload_index.assert_awaited_once()
        self.assertEqual(store.query_points.await_count, 2)
        query_filter = store.query_points.call_args.kwargs["query_filter"]
        self.assertEqual(query_filter.must[0].match.value, "acme/demo@abc123")
        self.assertEqual(query_filter.must_not[0].has_id, [repo_index.point_id("acme/demo")])
