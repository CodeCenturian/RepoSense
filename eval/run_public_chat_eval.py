"""Evaluate the public chat API against code-backed expectations and live metadata."""

import argparse
import json
import os
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path
from statistics import median
from time import perf_counter
from urllib.parse import quote, unquote, urlsplit

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
REFERENCE = re.compile(r"\[([0-9]+)\]|【([0-9]+)】")
LINE_RANGE = re.compile(r"L([0-9]+)(?:-L([0-9]+))?")
ABSTENTION = re.compile(r"couldn[’']t (?:find|verify)|insufficient|cannot determine|not (?:documented|specified)", re.I)


def contains_all(patterns, value):
    return all(re.search(pattern, value, re.I) for pattern in patterns)


def stream_answer(client, case):
    payload = {"repo": case["repo"], "messages": [{"role": "user", "content": case["question"]}]}
    stages = []
    start = perf_counter()
    with client.stream("POST", "/api/repos/chat/stream", json=payload) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if not line.startswith("data: "):
                continue
            event = json.loads(line[6:])
            if event.get("type") == "node_start":
                stages.append(event["node"])
            elif event.get("type") == "answer":
                return event, stages, round(perf_counter() - start, 3)
            elif "message" in event:
                raise RuntimeError(event["message"])
    raise RuntimeError("No answer event received.")


class Evidence:
    def __init__(self, client):
        self.client = client

    @lru_cache(maxsize=64)
    def file_lines(self, repo, revision, path):
        response = self.client.get(f"https://raw.githubusercontent.com/{repo}/{revision}/{quote(path)}")
        response.raise_for_status()
        return response.text.splitlines()

    def cited_excerpt(self, repo, source):
        url = urlsplit(source["url"])
        prefix = f"/{repo}/blob/"
        if url.scheme != "https" or url.netloc != "github.com" or not url.path.startswith(prefix):
            raise ValueError("Citation is not a GitHub source link in the selected repository.")
        revision, _, encoded_path = url.path[len(prefix):].partition("/")
        path = unquote(encoded_path)
        if not re.fullmatch(r"[0-9a-f]{40}", revision) or path != source["path"]:
            raise ValueError("Citation must link the returned file at a pinned Git revision.")
        match = LINE_RANGE.fullmatch(url.fragment)
        if not match:
            raise ValueError("Citation has no line range.")
        first = int(match[1])
        last = int(match[2] or match[1])
        lines = self.file_lines(repo, revision, path)
        snippet = source["snippet"]
        if not 1 <= first <= last <= len(lines) or not snippet:
            raise ValueError("Citation line range or excerpt is invalid.")
        actual = "\n".join(lines[first - 1:last])
        # The app caps each excerpt at 750 characters, including any final partial line.
        if snippet != actual[:750]:
            raise ValueError("Returned excerpt differs from the cited lines.")
        return path, snippet

    def live_counts(self, repo):
        token = os.getenv("GITHUB_TOKEN")
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        response = self.client.get(f"https://api.github.com/repos/{repo}", headers=headers)
        response.raise_for_status()
        data = response.json()
        return data["stargazers_count"], data["forks_count"]


def evaluate(case, event, evidence):
    answer = event["answer"]
    if case.get("abstain"):
        return {"abstention": bool(ABSTENTION.search(answer))}
    if case.get("live_counts"):
        stars, forks = evidence.live_counts(case["repo"])
        return {
            "live_values": event.get("live") is True and contains_all(
                [rf"\*\*{stars:,}\*\* stars?\b", rf"\*\*{forks:,}\*\* forks?\b"], answer
            ),
            "live_source": [source["url"] for source in event["sources"]] == [f"https://github.com/{case['repo']}"],
        }

    checks = {
        "answer_concepts": contains_all(case["answer_patterns"], answer),
        "citation_integrity": False,
        "citation_evidence": False,
    }
    citations = {int(a or b) for a, b in REFERENCE.findall(answer)}
    sources = event["sources"]
    if citations and all(1 <= index <= len(sources) for index in citations):
        try:
            excerpts = [evidence.cited_excerpt(case["repo"], sources[index - 1]) for index in sorted(citations)]
        except (ValueError, httpx.HTTPError) as exc:
            print(f"  Citation check failed: {exc}")
        else:
            checks["citation_integrity"] = True
            matched = "\n".join(text for path, text in excerpts if path in case["evidence_paths"])
            checks["citation_evidence"] = contains_all(case["evidence_patterns"], matched)
    return checks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", default="http://localhost:8000")
    parser.add_argument("--output", type=Path, help="Optional JSON report with full answers and checks")
    args = parser.parse_args()
    load_dotenv(ROOT.parent / ".env")
    cases = json.loads((ROOT / "public_chat_cases.json").read_text())
    results = []
    with httpx.Client(base_url=args.api, timeout=65) as app, httpx.Client(timeout=15) as github:
        evidence = Evidence(github)
        for case in cases:
            row = {"id": case["id"], "repo": case["repo"], "question": case["question"]}
            try:
                event, stages, seconds = stream_answer(app, case)
                checks = evaluate(case, event, evidence)
                row.update(checks=checks, stages=stages, seconds=seconds, answer=event["answer"], sources=event["sources"])
            except (RuntimeError, httpx.HTTPError, KeyError, ValueError) as exc:
                row.update(checks={"request": False}, error=str(exc))
            row["pass"] = all(row["checks"].values())
            results.append(row)
            status = "PASS" if row["pass"] else "FAIL"
            print(f"{status} {case['id']}: {row.get('error', row['checks'])}", flush=True)

    totals, passed = Counter(), Counter()
    for row in results:
        totals.update(row["checks"].keys())
        passed.update(key for key, value in row["checks"].items() if value)
    summary = {key: {"passed": passed[key], "total": total} for key, total in totals.items()}
    durations = [row["seconds"] for row in results if "seconds" in row]
    report = {
        "cases_passed": sum(row["pass"] for row in results), "cases_total": len(results),
        "checks": summary, "median_answer_seconds": median(durations) if durations else None, "results": results,
    }
    print(json.dumps({key: val for key, val in report.items() if key != "results"}, indent=2))
    if args.output:
        args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    return 0 if all(row["pass"] for row in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
