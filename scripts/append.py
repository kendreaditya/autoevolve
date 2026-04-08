#!/usr/bin/env python3
"""
autoevolve append.py — Append an experiment result to the archive.

Called by the coordinator once per completed worker. Appends a row to
.autoevolve/archive.jsonl and, if the experiment improved on its island's
current best, copies the new program to islands/island-N/current.py.

Usage:
    python append.py \\
        --exp-id exp-00043 \\
        --parent-id exp-00031 \\
        --island 2 \\
        --score 2.783 \\
        --mutation-type diff \\
        --model claude-haiku-4-5-20251001 \\
        --description "Increased depth 8->10" \\
        --reflection "Depth scaling looks promising, try 12 next" \\
        --status ok

Scores can be passed as "null" for failed experiments.
"""

import argparse
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path


def load_config(task_dir: Path) -> dict:
    cfg_path = task_dir / "autoevolve.config.json"
    if not cfg_path.exists():
        print(f"ERROR: {cfg_path} not found. Run init.py first.", file=sys.stderr)
        sys.exit(1)
    return json.loads(cfg_path.read_text())


def load_archive(archive_path: Path) -> list[dict]:
    if not archive_path.exists():
        return []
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


def island_best_score(rows: list[dict], island: int, direction: str) -> float | None:
    best = None
    for r in rows:
        if r.get("island") != island:
            continue
        if r.get("status") != "ok":
            continue
        score = r.get("score")
        if score is None:
            continue
        if best is None or is_better(score, best, direction):
            best = score
    return best


def island_generation(rows: list[dict], island: int) -> int:
    """Count of non-baseline experiments already recorded in this island."""
    return sum(1 for r in rows if r.get("island") == island)


def main() -> int:
    parser = argparse.ArgumentParser(description="Append an experiment to the archive")
    parser.add_argument("--task-dir", default=".", help="Task directory (default: current)")
    parser.add_argument("--exp-id", required=True)
    parser.add_argument("--parent-id", required=True)
    parser.add_argument("--island", type=int, required=True)
    parser.add_argument("--score", required=True, help="Float or 'null' for failed runs")
    parser.add_argument("--mutation-type", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--description", required=True)
    parser.add_argument("--reflection", default="")
    parser.add_argument("--status", required=True, choices=["ok", "fail"])
    parser.add_argument("--stderr-tail", default="")
    args = parser.parse_args()

    task_dir = Path(args.task_dir).resolve()
    ae_dir = task_dir / ".autoevolve"
    if not ae_dir.exists():
        print(f"ERROR: {ae_dir} not found. Run init.py first.", file=sys.stderr)
        return 1

    config = load_config(task_dir)
    direction = config.get("score_direction", "minimize")

    archive_path = ae_dir / "archive.jsonl"
    rows = load_archive(archive_path)

    # Parse score
    if args.score.lower() in ("null", "none", ""):
        score: float | None = None
    else:
        try:
            score = float(args.score)
        except ValueError:
            print(f"ERROR: --score must be a float or 'null', got {args.score!r}", file=sys.stderr)
            return 1

    # Compute generation for this island BEFORE appending
    generation = island_generation(rows, args.island) + 1

    row = {
        "exp_id": args.exp_id,
        "parent_id": args.parent_id,
        "island": args.island,
        "score": score,
        "mutation_type": args.mutation_type,
        "model": args.model,
        "description": args.description,
        "reflection": args.reflection,
        "status": args.status,
        "stderr_tail": args.stderr_tail[:500] if args.stderr_tail else "",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "generation": generation,
    }

    # Append to archive
    with archive_path.open("a") as f:
        f.write(json.dumps(row) + "\n")

    # If improved, update island current.py
    improved = False
    if args.status == "ok" and score is not None:
        prev_best = island_best_score(rows, args.island, direction)
        if prev_best is None or is_better(score, prev_best, direction):
            exp_program = ae_dir / "experiments" / args.exp_id / "program.py"
            island_current = ae_dir / "islands" / f"island-{args.island}" / "current.py"
            if exp_program.exists():
                shutil.copy(exp_program, island_current)
                improved = True
            else:
                print(
                    f"WARNING: {exp_program} missing; island current.py not updated",
                    file=sys.stderr,
                )

    # Print compact confirmation
    msg_parts = [
        f"appended {args.exp_id}",
        f"island={args.island}",
        f"gen={generation}",
        f"score={'null' if score is None else f'{score:.6g}'}",
        f"status={args.status}",
    ]
    if improved:
        msg_parts.append("IMPROVED (island current.py updated)")
    print(" ".join(msg_parts))
    return 0


if __name__ == "__main__":
    sys.exit(main())
