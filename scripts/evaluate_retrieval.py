"""Compare retrieval modes with Hit Rate@K, MRR and latency.

Runs against the search API, so the API must be up and the demo data seeded.

    .venv/Scripts/python.exe scripts/evaluate_retrieval.py --kb-id <KB_ID>
"""

import argparse
import json
import math
import time
from pathlib import Path

import httpx

DEFAULT_EVAL_SET = Path(__file__).parent / "eval_set.jsonl"

MODES = {
    "vector": {"use_keyword": False, "use_rerank": False},
    "hybrid": {"use_keyword": True, "use_rerank": False},
    "hybrid-rerank": {"use_keyword": True, "use_rerank": True},
}


def load_eval_set(path: Path) -> list[dict]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def percentile(values: list[float], ratio: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, math.ceil(ratio * len(ordered)) - 1)
    return ordered[index]


def run_mode(
    client: httpx.Client,
    headers: dict[str, str],
    kb_id: str,
    cases: list[dict],
    mode: str,
    top_k: int,
    sleep_seconds: float,
) -> dict:
    flags = MODES[mode]
    hits = 0
    hits_at_1 = 0
    reciprocal_rank_sum = 0.0
    latencies: list[float] = []
    misses: list[str] = []

    for case in cases:
        started = time.perf_counter()
        response = client.post(
            f"/api/v1/kbs/{kb_id}/search",
            headers=headers,
            json={
                "query": case["question"],
                "top_k": top_k,
                **flags,
            },
        )
        latency_ms = (time.perf_counter() - started) * 1000
        response.raise_for_status()
        results = response.json()
        latencies.append(latency_ms)

        expected = case["expected"].lower()
        rank = next(
            (
                index
                for index, result in enumerate(results, start=1)
                if expected in result["content"].lower()
            ),
            None,
        )
        if rank is not None:
            hits += 1
            if rank == 1:
                hits_at_1 += 1
            reciprocal_rank_sum += 1.0 / rank
        else:
            misses.append(case["question"])

        if sleep_seconds > 0:
            time.sleep(sleep_seconds)

    total = len(cases)
    return {
        "hit_at_1": hits_at_1 / total,
        "hit_rate": hits / total,
        "mrr": reciprocal_rank_sum / total,
        "avg_ms": sum(latencies) / total,
        "p95_ms": percentile(latencies, 0.95),
        "misses": misses,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--api-url", default="http://localhost:8000")
    parser.add_argument("--email", default="demo@example.com")
    parser.add_argument("--password", default="DemoPass123!")
    parser.add_argument("--kb-id", required=True)
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--eval-set", type=Path, default=DEFAULT_EVAL_SET)
    parser.add_argument(
        "--modes",
        default="vector,hybrid,hybrid-rerank",
        help="comma-separated: vector,hybrid,hybrid-rerank",
    )
    parser.add_argument(
        "--sleep",
        type=float,
        default=1.0,
        help="seconds between requests, keeps the search rate limit happy",
    )
    args = parser.parse_args()

    modes = [mode.strip() for mode in args.modes.split(",") if mode.strip()]
    unknown = [mode for mode in modes if mode not in MODES]
    if unknown:
        raise SystemExit(f"unknown modes: {unknown}")

    cases = load_eval_set(args.eval_set)
    if not cases:
        raise SystemExit("eval set is empty")

    with httpx.Client(
        base_url=args.api_url, timeout=180.0, trust_env=False
    ) as client:
        login = client.post(
            "/api/v1/auth/login",
            json={"email": args.email, "password": args.password},
        )
        login.raise_for_status()
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

        print(f"cases: {len(cases)}, top_k: {args.top_k}, kb: {args.kb_id}")
        print(
            f"{'mode':<16}{'Hit@1':>8}{'Hit@K':>8}"
            f"{'MRR':>9}{'avg ms':>10}{'p95 ms':>10}"
        )
        print("-" * 65)

        results: dict[str, dict] = {}
        for mode in modes:
            result = run_mode(
                client,
                headers,
                args.kb_id,
                cases,
                mode,
                args.top_k,
                args.sleep,
            )
            results[mode] = result
            print(
                f"{mode:<16}{result['hit_at_1']:>7.1%}"
                f"{result['hit_rate']:>7.1%}"
                f"{result['mrr']:>9.4f}"
                f"{result['avg_ms']:>10.0f}"
                f"{result['p95_ms']:>10.0f}"
            )

        misses = results[modes[-1]]["misses"]
        if misses:
            print(f"\nMisses in {modes[-1]}:")
            for question in misses:
                print(f"  - {question}")


if __name__ == "__main__":
    main()
