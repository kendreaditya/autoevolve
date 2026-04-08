#!/usr/bin/env python3
"""
eval.py — autoevolve evaluator for autoresearch's train.py.

Substitutes the candidate program for train.py, runs `uv run train.py`, and
echoes stdout so autoevolve's score_regex can parse `val_bpb:`. Always
restores train.py to the canonical baseline (from .autoevolve/experiments/
exp-00000/program.py) on exit, even if killed mid-run.

Uses an exclusive file lock at .autoevolve/eval.lock so that parallel
autoevolve workers (one per island) serialize on the single GPU.

Constraints honored from autoresearch/program.md:
- 5-minute training budget is enforced inside train.py itself
- Hard 10-minute wall-clock cap per experiment (compile + startup + train + eval)
- train.py is the only file that changes during an experiment

Usage:
    python eval.py <candidate-program-path>

Exits with:
    0    success (val_bpb line should be in stdout)
    1    bad arguments or missing baseline
    124  timeout (uv run train.py exceeded hard cap)
    >0   non-zero exit from uv run train.py
"""

import fcntl
import os
import shutil
import subprocess
import sys
from pathlib import Path

# Use .absolute() not .resolve() so this works when eval.py is symlinked from
# the canonical example dir into the actual task directory.
TASK_DIR = Path(__file__).absolute().parent
TRAIN_FILE = TASK_DIR / "train.py"
BASELINE = TASK_DIR / ".autoevolve" / "experiments" / "exp-00000" / "program.py"
LOCK_FILE = TASK_DIR / ".autoevolve" / "eval.lock"

# Hard wall-clock cap per autoresearch/program.md: "If a run exceeds 10 minutes,
# kill it and treat it as a failure."
TIMEOUT_SECONDS = 600


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: python eval.py <candidate-program-path>", file=sys.stderr)
        return 1

    candidate = Path(sys.argv[1]).resolve()
    if not candidate.exists():
        print(f"ERROR: candidate {candidate} does not exist", file=sys.stderr)
        return 1
    if not BASELINE.exists():
        print(
            f"ERROR: baseline {BASELINE} does not exist. "
            "Run autoevolve init.py first.",
            file=sys.stderr,
        )
        return 1

    LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
    lock_fd = os.open(str(LOCK_FILE), os.O_CREAT | os.O_RDWR)

    try:
        # Serialize on the single GPU across parallel autoevolve workers
        fcntl.flock(lock_fd, fcntl.LOCK_EX)

        # Always start clean — in case a previous run left train.py dirty
        shutil.copy(BASELINE, TRAIN_FILE)

        # Substitute the candidate for train.py
        shutil.copy(candidate, TRAIN_FILE)

        try:
            result = subprocess.run(
                ["uv", "run", "train.py"],
                cwd=str(TASK_DIR),
                capture_output=True,
                text=True,
                timeout=TIMEOUT_SECONDS,
            )
            # Echo stdout so autoevolve's score_regex can match "val_bpb:"
            print(result.stdout)
            if result.stderr:
                print(result.stderr, file=sys.stderr)
            return result.returncode
        except subprocess.TimeoutExpired as e:
            print(
                f"EVAL TIMEOUT: uv run train.py exceeded {TIMEOUT_SECONDS}s",
                file=sys.stderr,
            )
            if e.stdout:
                out = e.stdout.decode() if isinstance(e.stdout, bytes) else e.stdout
                print(out)
            if e.stderr:
                err = e.stderr.decode() if isinstance(e.stderr, bytes) else e.stderr
                print(err, file=sys.stderr)
            return 124
        finally:
            # Always restore train.py from baseline so the repo stays clean
            shutil.copy(BASELINE, TRAIN_FILE)
    finally:
        fcntl.flock(lock_fd, fcntl.LOCK_UN)
        os.close(lock_fd)


if __name__ == "__main__":
    sys.exit(main())
