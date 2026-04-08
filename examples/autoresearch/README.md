# autoresearch example

Run Karpathy's [autoresearch](https://github.com/karpathy/autoresearch) task
inside autoevolve. Same research problem (minimize `val_bpb` on a small GPT
training setup), same constraints (5-minute training budget, only `train.py`
changes), but driven by autoevolve's evolutionary search with multiple
islands and a bounded-context coordinator instead of a single greedy agent.

## What this example is

Two files that, when deployed into your local autoresearch checkout, let you
invoke the autoevolve skill against autoresearch's `train.py`:

- **`eval.py`** — the evaluator wrapper. Substitutes a candidate program for
  `train.py`, runs `uv run train.py`, echoes stdout so autoevolve can parse
  the `val_bpb:` line, then restores `train.py` from the canonical baseline.
  Uses an exclusive file lock at `.autoevolve/eval.lock` to **serialize
  parallel island workers on the single GPU**.
- **`autoevolve.config.json`** — the autoevolve config tuned for this task:
  `val_bpb` score regex, `minimize` direction, 3 islands, 660s per-experiment
  time budget.

## Prerequisites

- An autoresearch checkout (e.g. `~/workspace/decision-frontier/autoresearch/`)
- A single NVIDIA GPU that autoresearch runs on (H100 tested per Karpathy's
  README). Other GPUs may work with the tweaks documented in autoresearch's
  README.
- `uv` installed, and `uv sync` + `uv run prepare.py` already done in the
  autoresearch directory so the training pipeline is warm.
- autoevolve's `evolve-worker` agent and `autoevolve` skill discoverable by
  Claude Code (see the top-level `autoevolve/README.md` for symlink setup).

## Deploy

From your autoresearch checkout, copy (or symlink) these two files in:

```bash
cd ~/workspace/decision-frontier/autoresearch

# Option A — copy (simplest, easy to modify locally):
cp ../autoevolve/examples/autoresearch/eval.py .
cp ../autoevolve/examples/autoresearch/autoevolve.config.json .

# Option B — symlink (so upstream changes flow through):
ln -s ../autoevolve/examples/autoresearch/eval.py eval.py
ln -s ../autoevolve/examples/autoresearch/autoevolve.config.json autoevolve.config.json
```

Then initialize the autoevolve state tree:

```bash
python ../autoevolve/scripts/init.py
```

This creates `.autoevolve/` in the autoresearch directory with:
- `archive.jsonl` containing the baseline experiment `exp-00000`
- 3 islands, each seeded with the current `train.py`
- `strategy_notes.md` as a blank working memory template
- `experiments/exp-00000/program.py` — the canonical baseline that `eval.py`
  restores `train.py` to after every experiment

## Run

From Claude Code, in the autoresearch directory:

```
/autoevolve
```

The coordinator will:

1. Read `autoevolve.config.json` and `strategy_notes.md`
2. Query island stats via `../autoevolve/scripts/query.py stats`
3. For each island, pick a parent and a mutation type
4. Generate briefs via `../autoevolve/scripts/worker_brief.py ...`
5. **Dispatch 3 `evolve-worker` subagents in parallel.** Each worker reads
   its brief, mutates the parent program, writes the mutation to
   `.autoevolve/experiments/exp-NNNNN/program.py`, then runs
   `timeout 655 python eval.py .autoevolve/experiments/exp-NNNNN/program.py`.
6. Workers queue at the GPU lock (held by `eval.py`) so only one actual
   training run happens at a time. The mutation step itself is parallel.
7. Each worker parses `val_bpb:` from stdout, writes `result.json`, returns
   a structured JSON result to the coordinator.
8. The coordinator appends results to the archive, updates `current.py` for
   any island that improved, updates `strategy_notes.md` with observations,
   and starts the next generation.

## What's preserved from autoresearch

- **Only `train.py` changes during experiments** — `eval.py` substitutes the
  candidate, runs training, then restores `train.py` from
  `.autoevolve/experiments/exp-00000/program.py` (even on failure or timeout).
- **5-minute training budget** — enforced inside `train.py` itself, unchanged.
- **10-minute wall-clock hard cap** — `eval.py` has `TIMEOUT_SECONDS = 600`.
- **No new packages** — workers only mutate code; `eval.py` just runs
  `uv run train.py`.
- **`prepare.py` is read-only** — it's not in any evolvable path.

## What's different

- **Multi-island exploration.** autoresearch is a single trajectory; this is
  3 parallel trajectories with distinct histories. Each island can pursue a
  different research direction.
- **Bounded coordinator context.** The autoevolve coordinator never reads
  `train.py`, `run.log`, `archive.jsonl`, or any experiment file. It only
  reads JSON summaries via `query.py`. Unlike autoresearch, where context
  grows with every iteration, autoevolve's coordinator context stays flat
  regardless of how many generations run.
- **Persistent strategy notes.** `strategy_notes.md` is the coordinator's
  working memory — hypotheses, per-island observations, "what I want to try
  next." This persists across generations and across Claude Code sessions.
- **Stateless workers.** Each experiment is done by a fresh haiku subagent
  that only sees the parent program, applies one mutation, and returns. No
  context bleed between experiments.

## Tuning

Edit `autoevolve.config.json` if you want different behavior:

- **`num_islands`**: `1` for single-trajectory (closest to vanilla
  autoresearch), `3` or more for parallel exploration. Workers serialize at
  the GPU regardless, so more islands = more variety, not more speed.
- **`time_budget_seconds`**: worker-level wall-clock budget. Should be
  slightly larger than `eval.py`'s `TIMEOUT_SECONDS` (600) to give the
  worker time to parse output and return.
- **`models`**: the coordinator escalates from the first (cheap) to later
  (expensive) models when an island stagnates or an experiment is
  high-stakes.

## Audit

After a run, check that the coordinator maintained discipline:

```bash
# Archive grew
wc -l .autoevolve/archive.jsonl

# Island current.py files actually changed if improvements happened
diff .autoevolve/experiments/exp-00000/program.py .autoevolve/islands/island-1/current.py

# train.py was restored to baseline after the last run (should match exp-00000)
diff train.py .autoevolve/experiments/exp-00000/program.py

# Strategy notes should read like a research log, not a chatter dump
cat .autoevolve/strategy_notes.md
```

The big test: review the coordinator's Claude Code session log. It should
only ever have `Read` on `strategy_notes.md`, `autoevolve.config.json`, and
brief files — never on `train.py`, `archive.jsonl`, or any
`experiments/exp-NNNNN/*`. If you see direct reads of those, the discipline
rules in `SKILL.md` need to be tightened.
