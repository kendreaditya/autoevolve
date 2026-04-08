#!/usr/bin/env python3
"""
autoevolve init.py — Initialize a task directory for evolutionary search.

Creates .autoevolve/ tree with:
- archive.jsonl containing a baseline experiment (exp-00000)
- strategy_notes.md (template for the coordinator's working memory)
- islands/island-1..N/current.py (copies of the baseline program)
- experiments/exp-00000/ (the baseline program)
- briefs/ (empty, populated per-generation by worker_brief.py)
- autoevolve.config.json (created with defaults if missing)

Usage:
    python init.py                   # init current directory
    python init.py --task-dir /path  # init specific directory
    python init.py --force           # overwrite existing .autoevolve/
"""

import argparse
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path


DEFAULT_CONFIG = {
    "baseline_file": "train.py",
    "eval_command": "python eval.py {program}",
    "score_regex": r"score[= ]([0-9.eE+-]+)",
    "score_direction": "minimize",
    "num_islands": 3,
    "models": ["claude-haiku-4-5-20251001", "claude-sonnet-4-6"],
    "time_budget_seconds": 360,
}


def build_strategy_notes(num_islands: int) -> str:
    lines = [
        "# Strategy Notes",
        "",
        "This is the coordinator's working memory. Write observations, hypotheses,",
        "and plans for future generations here. Keep it under ~2000 words. Prune old",
        "notes when they stop being useful.",
        "",
        "DO NOT write raw scores, code snippets, or tracebacks here. Those live in",
        "the archive and the experiment directories. Use this file for *reasoning*.",
        "",
        "## Current hypothesis",
        "",
        "(empty — first run)",
        "",
        "## Per-island observations",
        "",
    ]
    for i in range(1, num_islands + 1):
        lines.append(f"### island-{i}")
        lines.append("(empty)")
        lines.append("")
    lines.extend([
        "## What I've learned",
        "(empty)",
        "",
        "## What I want to try next",
        "(empty)",
        "",
    ])
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Initialize an autoevolve task directory")
    parser.add_argument("--task-dir", default=".", help="Task directory (default: current)")
    parser.add_argument("--force", action="store_true", help="Overwrite existing .autoevolve/")
    args = parser.parse_args()

    task_dir = Path(args.task_dir).resolve()
    if not task_dir.exists():
        print(f"ERROR: task-dir does not exist: {task_dir}", file=sys.stderr)
        return 1

    ae_dir = task_dir / ".autoevolve"
    if ae_dir.exists() and not args.force:
        print(f"ERROR: {ae_dir} already exists. Use --force to overwrite.", file=sys.stderr)
        return 1
    if ae_dir.exists() and args.force:
        shutil.rmtree(ae_dir)

    # Create or load config
    config_path = task_dir / "autoevolve.config.json"
    if not config_path.exists():
        config_path.write_text(json.dumps(DEFAULT_CONFIG, indent=2) + "\n")
        config = dict(DEFAULT_CONFIG)
        created_config = True
    else:
        config = json.loads(config_path.read_text())
        created_config = False

    # Fill in defaults for any missing keys
    for k, v in DEFAULT_CONFIG.items():
        config.setdefault(k, v)

    num_islands = int(config["num_islands"])
    baseline_file = task_dir / config["baseline_file"]

    # Create directory tree
    (ae_dir / "islands").mkdir(parents=True, exist_ok=True)
    (ae_dir / "experiments").mkdir(parents=True, exist_ok=True)
    (ae_dir / "briefs").mkdir(parents=True, exist_ok=True)

    # Baseline experiment exp-00000 — shared root for all islands
    baseline_exp_dir = ae_dir / "experiments" / "exp-00000"
    baseline_exp_dir.mkdir(parents=True, exist_ok=True)
    baseline_program_path = baseline_exp_dir / "program.py"
    if baseline_file.exists():
        shutil.copy(baseline_file, baseline_program_path)
    else:
        baseline_program_path.write_text(
            "# Baseline file missing at init time.\n"
            f"# Create {config['baseline_file']} in the task directory\n"
            "# then re-run `init.py --force` before invoking the skill.\n"
        )

    # Write baseline row to archive
    baseline_row = {
        "exp_id": "exp-00000",
        "parent_id": None,
        "island": None,
        "score": None,
        "mutation_type": "baseline",
        "model": None,
        "description": f"Initial baseline from {config['baseline_file']}",
        "reflection": "",
        "status": "baseline",
        "stderr_tail": "",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "generation": 0,
    }
    archive_path = ae_dir / "archive.jsonl"
    archive_path.write_text(json.dumps(baseline_row) + "\n")

    # Create per-island current.py (starting point for each island)
    for i in range(1, num_islands + 1):
        island_dir = ae_dir / "islands" / f"island-{i}"
        island_dir.mkdir(parents=True, exist_ok=True)
        if baseline_file.exists():
            shutil.copy(baseline_file, island_dir / "current.py")
        else:
            (island_dir / "current.py").write_text("# baseline placeholder\n")

    # Strategy notes
    notes_path = ae_dir / "strategy_notes.md"
    notes_path.write_text(build_strategy_notes(num_islands))

    # Summary
    print(f"Initialized autoevolve in: {task_dir}")
    print(f"  config:         {config_path.name}" + (" (created default)" if created_config else " (existing)"))
    print(f"  archive:        .autoevolve/archive.jsonl (1 baseline row)")
    print(f"  islands:        {num_islands}")
    print(f"  strategy notes: .autoevolve/strategy_notes.md")
    baseline_status = "found" if baseline_file.exists() else "MISSING — create it before running"
    print(f"  baseline file:  {config['baseline_file']} ({baseline_status})")
    print()
    print("Next steps:")
    print(f"  1. Review autoevolve.config.json (score_regex, eval_command, etc.)")
    print(f"  2. Ensure {config['baseline_file']} exists and can be evaluated by {config['eval_command']}")
    print(f"  3. Invoke /autoevolve from Claude Code in this directory")
    return 0


if __name__ == "__main__":
    sys.exit(main())
