import asyncio
import json
import os
import sys

from langchain_groq import ChatGroq

sys.path.append(os.path.join(os.path.dirname(__file__), "..", "backend", "agents"))
from graph_agent import build_graph

# Initialize the Judge LLM
# Changed `model` to `model_name` to prevent LangChain warnings, and used the llama3-8b model
# which is blazing fast for YES/NO evaluations on Groq.
judge_llm = ChatGroq(
    model_name="llama-3.1-8b-instant",
    api_key=os.environ.get("GROQ_API_KEY"),
    temperature=0
)

async def judge_uncertainty(answer_text):
    """
    LLM-as-a-Judge: Asks Groq if the agent properly admitted it didn't know.
    This replaces brittle keyword matching.
    """
    prompt = f"""You are an expert grader evaluating an AI agent's response.
Did the AI explicitly state that the information is missing, not provided, or that it cannot answer the question?
Answer with exactly YES or NO.

AI's Answer:
{answer_text}"""

    try:
        response = await judge_llm.ainvoke(prompt)
        # If the LLM says "YES", it means the agent successfully admitted uncertainty
        return "yes" in response.content.strip().lower()
    except Exception as e:
        print(f"Judge LLM failed: {e}")
        return False

# FIX: Added 'async' here because we use 'await' inside it
async def check_answer(answer_text, expected_keywords, expect_uncertainty):
    """
    Check if the answer contains the expected keywords or properly admits uncertainty via the Judge LLM.
    """
    answer_lower = answer_text.lower()

    if expect_uncertainty:
        # Route 1: Hallucination Check (LLM-as-a-Judge)
        said_uncertain = await judge_uncertainty(answer_text)
        return said_uncertain, "Correctly admitted uncertainty" if said_uncertain else "FAILED — hallucinated or gave a confident answer instead of saying 'I don't know'."

    # Route 2: Correctness Check (Keyword Heuristic)
    # Success = it hit enough of the expected keywords
    hits = sum(1 for kw in expected_keywords if kw.lower() in answer_lower)
    total = len(expected_keywords)
    passed = hits >= max(1, total // 2)  # pass if it hits at least half of the expected keywords
    return passed, f"Matched {hits}/{total} expected keywords"

async def run_eval():
    with open(os.path.join(os.path.dirname(__file__), "golden_set.json")) as f:
        questions = json.load(f)

    app = await build_graph()
    results = []

    for q in questions:
        print(f"\nRunning: {q['id']} — {q['question'][:60]}...")
        try:
            result = await app.ainvoke({
                "messages": [{"role": "user", "content": q["question"]}],
                "draft_answer": "",
                "final_answer": ""
            })
            answer = result["final_answer"]

            # FIX: Added 'await' here because check_answer is now an async function
            passed, detail = await check_answer(answer, q["expected_keywords"], q["expect_uncertainty"])

        except Exception as e:
            answer = f"ERROR: {e}"
            passed, detail = False, f"Crashed during execution: {e}"

        results.append({
            "id": q["id"],
            "question": q["question"],
            "answer": answer,
            "passed": passed,
            "detail": detail
        })

        print(f"  {'PASS' if passed else 'FAIL'} — {detail}")

    total_passed = sum(1 for r in results if r["passed"])
    total = len(results)
    accuracy = (total_passed / total) * 100

    print(f"\n=== EVAL SUMMARY ===")
    print(f"Passed: {total_passed}/{total} ({accuracy:.1f}%)")

    # save full results to a file for your README later
    output_path = os.path.join(os.path.dirname(__file__), "eval_results.json")
    with open(output_path, "w") as f:
        json.dump({"accuracy": accuracy, "results": results}, f, indent=2)
    print(f"Full results saved to {output_path}")

if __name__ == "__main__":
    asyncio.run(run_eval())