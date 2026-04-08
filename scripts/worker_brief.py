#!/usr/bin/env python3
"""
autoevolve worker_brief.py — Build the brief JSON that a worker receives.

Called by the coordinator once per worker dispatch. Allocates a new experiment
ID, creates its experiment directory, and writes a brief JSON file that tells
the worker exactly what to do.

Usage:
    python worker_brief.py \\
        --island 2 \\
        --parent exp-00031 \\
        --mutation diff \\
        --model claude-haiku-4-5-20251001

Prints the brief path to stdout. The coordinator passes that path to the
evolve-worker subagent.
"""

import argparse
import json
import sys
from pathlib import Path


def load_config(task_dir: Path) -> dict:
    cfg_path = task_dir / "autoevolve.config.json"
    if not cfg_path.exists():
        print(f"ERROR: {cfg_path} not found. Run init.py first.", file=sys.stderr)
        sys.exit(1)
    return json.loads(cfg_path.read_text())


def next_exp_id(ae_dir: Path) -> str:
    exp_dir = ae_dir / "experiments"
    existing_nums: list[int] = []
    for d in exp_dir.iterdir():
        if d.is_dir() and d.name.startswith("exp-"):
            try:
                existing_nums.append(int(d.name.split("-", 1)[1]))
            except ValueError:
                continue
    next_num = (max(existing_nums) + 1) if existing_nums else 1
    return f"exp-{next_num:05d}"


def parent_program_path(ae_dir: Path, parent_id: str) -> Path:
    p = ae_dir / "experiments" / parent_id / "program.py"
    if not p.exists():
        print(
            f"ERROR: parent program not found at {p}. "
            "Parent must be an exp-NNNNN with an existing experiments/ entry.",
            file=sys.stderr,
        )
        sys.exit(1)
    return p


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate a worker brief")
    parser.add_argument("--task-dir", default=".")
    parser.add_argument("--island", type=int, required=True)
    parser.add_argument("--parent", required=True, help="Parent exp_id (e.g. exp-00031)")
    parser.add_argument(
        "--mutation",
        required=True,
        choices=["diff", "full", "combine"],
        help="Mutation type",
    )
    parser.add_argument("--model", required=True, help="Model ID for the worker")
    args = parser.parse_args()

    task_dir = Path(args.task_dir).resolve()
    ae_dir = task_dir / ".autoevolve"
    if not ae_dir.exists():
        print(f"ERROR: {ae_dir} not found. Run init.py first.", file=sys.stderr)
        return 1

    config = load_config(task_dir)

    parent_path = parent_program_path(ae_dir, args.parent)

    # Allocate a new experiment id and directory
    exp_id = next_exp_id(ae_dir)
    new_exp_dir = ae_dir / "experiments" / exp_id
    new_exp_dir.mkdir(parents=True, exist_ok=False)

    brief = {
        "exp_id": exp_id,
        "island": args.island,
        "parent_id": args.parent,
        "parent_program_path": str(parent_path.relative_to(task_dir)),
        "mutation_type": args.mutation,
        "model": args.model,
        "eval_command": config["eval_command"],
        "score_regex": config["score_regex"],
        "score_direction": config.get("score_direction", "minimize"),
        "time_budget_seconds": int(config.get("time_budget_seconds", 360)),
        "output_program_path": str((new_exp_dir / "program.py").relative_to(task_dir)),
        "output_result_path": str((new_exp_dir / "result.json").relative_to(task_dir)),
        "task_dir": str(task_dir),
    }

    brief_path = ae_dir / "briefs" / f"island-{args.island}.json"
    brief_path.write_text(json.dumps(brief, indent=2) + "\n")

    # Print the brief path for the coordinator to use in the Agent dispatch
    print(str(brief_path.relative_to(task_dir)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
