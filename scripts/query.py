#!/usr/bin/env python3
"""
autoevolve query.py — The coordinator's ONLY read path into evolution state.

The coordinator never reads archive.jsonl, experiments/, or islands/ directly.
It always goes through this script, which returns bounded JSON views of state.

Subcommands:
    stats                        Per-island summary + global best
    top-k --island N --n K       Top K experiments in an island (best first)
    stagnant --threshold N       Islands stuck for >= N generations
    lineage --exp-id EXP         Parent chain from EXP back to baseline
    random --island N --exclude-top K
                                 Random experiment outside the island's top K
    failures --island N --n K    Last K failed experiments in an island
    best --island N              Path to the current best program for island N

All output is JSON to stdout, errors to stderr.

Usage:
    python query.py stats
    python query.py top-k --island 2 --n 5
    python query.py lineage --exp-id exp-00042
"""

import argparse
import json
import random
import sys
from pathlib import Path


def load_config(task_dir: Path) -> dict:
    cfg_path = task_dir / "autoevolve.config.json"
    if not cfg_path.exists():
        print(f"ERROR: {cfg_path} not found. Run init.py first.", file=sys.stderr)
        sys.exit(1)
    return json.loads(cfg_path.read_text())


def load_archive(ae_dir: Path) -> list[dict]:
    archive_path = ae_dir / "archive.jsonl"
    if not archive_path.exists():
        print(f"ERROR: {archive_path} not found. Run init.py first.", file=sys.stderr)
        sys.exit(1)
    rows = []
    for line in archive_path.read_text().splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def is_better(new: float, old: float, direction: str) -> bool:
    if direction == "minimize":
        return new < old
    return new > old


def best_row(rows: list[dict], direction: str) -> dict | None:
    best = None
    for r in rows:
        if r.get("status") != "ok":
            continue
        score = r.get("score")
        if score is None:
            continue
        if best is None or is_better(score, best["score"], direction):
            best = r
    return best


def island_rows(rows: list[dict], island: int) -> list[dict]:
    return [r for r in rows if r.get("island") == island]


def cmd_stats(task_dir: Path, ae_dir: Path, args) -> None:
    config = load_config(task_dir)
    direction = config.get("score_direction", "minimize")
    num_islands = int(config["num_islands"])
    rows = load_archive(ae_dir)

    islands = []
    for i in range(1, num_islands + 1):
        irows = island_rows(rows, i)
        completed = [r for r in irows if r.get("status") == "ok" and r.get("score") is not None]
        failures = [r for r in irows if r.get("status") == "fail"]

        best = None
        if completed:
            best = min(completed, key=lambda r: r["score"]) if direction == "minimize" else max(completed, key=lambda r: r["score"])

        # Stagnation: generations since last strict improvement
        stagnation = 0
        if completed:
            running_best = None
            last_improve_gen = 0
            for r in sorted(irows, key=lambda r: r.get("generation", 0)):
                if r.get("status") != "ok" or r.get("score") is None:
                    continue
                if running_best is None or is_better(r["score"], running_best, direction):
                    running_best = r["score"]
                    last_improve_gen = r.get("generation", 0)
            current_gen = max((r.get("generation", 0) for r in irows), default=0)
            stagnation = current_gen - last_improve_gen

        # Recent scores (most recent 10 completed experiments in this island)
        recent = sorted(completed, key=lambda r: r.get("generation", 0))[-10:]
        recent_scores = [
            {"exp_id": r["exp_id"], "gen": r.get("generation", 0), "score": r["score"]}
            for r in recent
        ]

        islands.append({
            "island": i,
            "generation": max((r.get("generation", 0) for r in irows), default=0),
            "total_experiments": len(irows),
            "total_completed": len(completed),
            "total_failures": len(failures),
            "best_score": best["score"] if best else None,
            "best_exp_id": best["exp_id"] if best else None,
            "stagnation": stagnation,
            "recent_scores": recent_scores,
        })

    global_best = best_row(rows, direction)

    out = {
        "num_islands": num_islands,
        "score_direction": direction,
        "total_archive_rows": len(rows),
        "islands": islands,
        "global_best": {
            "exp_id": global_best["exp_id"],
            "island": global_best["island"],
            "score": global_best["score"],
            "description": global_best.get("description", ""),
        } if global_best else None,
    }
    print(json.dumps(out, indent=2))


def cmd_top_k(task_dir: Path, ae_dir: Path, args) -> None:
    config = load_config(task_dir)
    direction = config.get("score_direction", "minimize")
    rows = load_archive(ae_dir)

    irows = island_rows(rows, args.island)
    completed = [r for r in irows if r.get("status") == "ok" and r.get("score") is not None]
    completed.sort(key=lambda r: r["score"], reverse=(direction == "maximize"))
    top = completed[: args.n]

    out = [
        {
            "exp_id": r["exp_id"],
            "parent_id": r.get("parent_id"),
            "generation": r.get("generation"),
            "score": r["score"],
            "mutation_type": r.get("mutation_type"),
            "model": r.get("model"),
            "description": r.get("description", ""),
            "reflection": r.get("reflection", ""),
        }
        for r in top
    ]
    # If the island has no completed experiments yet, return the baseline as a fallback parent
    if not out:
        out = [{
            "exp_id": "exp-00000",
            "parent_id": None,
            "generation": 0,
            "score": None,
            "mutation_type": "baseline",
            "model": None,
            "description": "Baseline (no experiments completed in this island yet)",
            "reflection": "",
        }]
    print(json.dumps(out, indent=2))


def cmd_stagnant(task_dir: Path, ae_dir: Path, args) -> None:
    config = load_config(task_dir)
    direction = config.get("score_direction", "minimize")
    num_islands = int(config["num_islands"])
    rows = load_archive(ae_dir)

    stuck = []
    for i in range(1, num_islands + 1):
        irows = island_rows(rows, i)
        completed = [r for r in irows if r.get("status") == "ok" and r.get("score") is not None]
        if not completed:
            continue
        running_best = None
        last_improve_gen = 0
        for r in sorted(irows, key=lambda r: r.get("generation", 0)):
            if r.get("status") != "ok" or r.get("score") is None:
                continue
            if running_best is None or is_better(r["score"], running_best, direction):
                running_best = r["score"]
                last_improve_gen = r.get("generation", 0)
        current_gen = max(r.get("generation", 0) for r in irows)
        stagnation = current_gen - last_improve_gen
        if stagnation >= args.threshold:
            stuck.append({
                "island": i,
                "stagnation": stagnation,
                "current_gen": current_gen,
                "best_score": running_best,
            })
    print(json.dumps(stuck, indent=2))


def cmd_lineage(task_dir: Path, ae_dir: Path, args) -> None:
    rows = load_archive(ae_dir)
    by_id = {r["exp_id"]: r for r in rows}
    if args.exp_id not in by_id:
        print(f"ERROR: exp_id {args.exp_id} not in archive", file=sys.stderr)
        sys.exit(1)

    chain = []
    cur = args.exp_id
    visited = set()
    while cur is not None and cur in by_id and cur not in visited:
        visited.add(cur)
        r = by_id[cur]
        chain.append({
            "exp_id": r["exp_id"],
            "generation": r.get("generation"),
            "score": r.get("score"),
            "mutation_type": r.get("mutation_type"),
            "description": r.get("description", ""),
        })
        cur = r.get("parent_id")
    print(json.dumps(chain, indent=2))


def cmd_random(task_dir: Path, ae_dir: Path, args) -> None:
    config = load_config(task_dir)
    direction = config.get("score_direction", "minimize")
    rows = load_archive(ae_dir)

    irows = island_rows(rows, args.island)
    completed = [r for r in irows if r.get("status") == "ok" and r.get("score") is not None]
    if not completed:
        print(json.dumps(None))
        return
    completed.sort(key=lambda r: r["score"], reverse=(direction == "maximize"))
    excluded = completed[: args.exclude_top]
    rest = [r for r in completed if r not in excluded]
    if not rest:
        # Fall back to anything
        rest = completed
    pick = random.choice(rest)
    print(json.dumps({
        "exp_id": pick["exp_id"],
        "generation": pick.get("generation"),
        "score": pick["score"],
        "mutation_type": pick.get("mutation_type"),
        "description": pick.get("description", ""),
    }, indent=2))


def cmd_failures(task_dir: Path, ae_dir: Path, args) -> None:
    rows = load_archive(ae_dir)
    irows = island_rows(rows, args.island)
    failures = [r for r in irows if r.get("status") == "fail"]
    failures.sort(key=lambda r: r.get("generation", 0), reverse=True)
    top = failures[: args.n]
    out = [
        {
            "exp_id": r["exp_id"],
            "generation": r.get("generation"),
            "mutation_type": r.get("mutation_type"),
            "description": r.get("description", ""),
            "stderr_tail": r.get("stderr_tail", ""),
        }
        for r in top
    ]
    print(json.dumps(out, indent=2))


def cmd_best(task_dir: Path, ae_dir: Path, args) -> None:
    current = ae_dir / "islands" / f"island-{args.island}" / "current.py"
    if not current.exists():
        print(f"ERROR: {current} does not exist", file=sys.stderr)
        sys.exit(1)
    print(json.dumps({"path": str(current)}))


def main() -> int:
    parser = argparse.ArgumentParser(description="Query autoevolve state")
    parser.add_argument("--task-dir", default=".", help="Task directory (default: current)")

    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("stats", help="Per-island summary + global best")

    p_top = sub.add_parser("top-k", help="Top K experiments in an island")
    p_top.add_argument("--island", type=int, required=True)
    p_top.add_argument("--n", type=int, default=5)

    p_stag = sub.add_parser("stagnant", help="Islands stuck for >= threshold generations")
    p_stag.add_argument("--threshold", type=int, default=20)

    p_lin = sub.add_parser("lineage", help="Parent chain for an experiment")
    p_lin.add_argument("--exp-id", required=True)

    p_rand = sub.add_parser("random", help="Random experiment outside top-K of an island")
    p_rand.add_argument("--island", type=int, required=True)
    p_rand.add_argument("--exclude-top", type=int, default=3)

    p_fail = sub.add_parser("failures", help="Recent failures in an island")
    p_fail.add_argument("--island", type=int, required=True)
    p_fail.add_argument("--n", type=int, default=5)

    p_best = sub.add_parser("best", help="Path to current best program for an island")
    p_best.add_argument("--island", type=int, required=True)

    args = parser.parse_args()

    task_dir = Path(args.task_dir).resolve()
    ae_dir = task_dir / ".autoevolve"
    if not ae_dir.exists():
        print(f"ERROR: {ae_dir} not found. Run init.py first.", file=sys.stderr)
        return 1

    dispatch = {
        "stats": cmd_stats,
        "top-k": cmd_top_k,
        "stagnant": cmd_stagnant,
        "lineage": cmd_lineage,
        "random": cmd_random,
        "failures": cmd_failures,
        "best": cmd_best,
    }
    dispatch[args.cmd](task_dir, ae_dir, args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
