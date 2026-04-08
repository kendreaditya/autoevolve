# autoevolve

Evolutionary code search as a Claude Code skill.

`autoevolve` is an experiment at a specific point on the spectrum between
"trust the LLM" agent frameworks and "impose explicit structure" ones:

- It borrows **autoresearch's philosophy** — the scaffolding IS the skill,
  state lives in files, no Python orchestration engine.
- It borrows **ShinkaEvolve's structure** — multiple parallel islands, an
  archive of past experiments, explicit parent selection, worker-based mutation.
- It adds a **strict coordinator/worker split** so the coordinator's context
  stays bounded forever, no matter how many generations you run.

The coordinator is a Claude Code skill (prose in `SKILL.md`). The workers
are stateless subagents. All shared state lives in files. The coordinator
never reads code, runs evaluations, or sees tracebacks — it only reads
summary JSON views produced by query scripts.

---

## Why this exists

`autoresearch` (Karpathy) proves that you can run an overnight research loop
with just a markdown file as the skill. But it's a **single greedy agent**
with unbounded context growth — over many iterations the agent's conversation
fills up with old experiment logs and gets dumber.

`ShinkaEvolve` (Sakana AI) proves that evolutionary search with islands,
archives, and smart parent selection works. But its orchestration is
thousands of lines of Python.

`autoevolve` is the untried combination: **ShinkaEvolve's structure expressed
as a Claude Code skill, with a strict discipline that keeps context bounded**.

---

## Architecture

```
                    ┌─────────────────────────┐
                    │   Coordinator (SKILL)    │
                    │                          │
                    │  Context kept bounded:   │
                    │  - strategy_notes.md     │
                    │  - query.py JSON views   │
                    │  - config.json           │
                    │                          │
                    │  Never reads:            │
                    │  - train.py              │
                    │  - archive.jsonl         │
                    │  - result.json           │
                    │  - eval.py               │
                    └────────────┬─────────────┘
                                 │
                                 │ dispatches N workers/generation
                                 │ (one per island, in parallel)
                                 ▼
        ┌────────────┬────────────┬────────────┬────────────┐
        │  Worker 1  │  Worker 2  │  Worker 3  │    ...     │
        │ (island 1) │ (island 2) │ (island 3) │            │
        │            │            │            │            │
        │ Read parent│ Read parent│ Read parent│            │
        │ Mutate     │ Mutate     │ Mutate     │            │
        │ Run eval.py│ Run eval.py│ Run eval.py│            │
        │ Parse score│ Parse score│ Parse score│            │
        │ Return JSON│ Return JSON│ Return JSON│            │
        └─────┬──────┴─────┬──────┴─────┬──────┴────────────┘
              │            │            │
              └────────────┼────────────┘
                           │
                           ▼
            ┌──────────────────────────────┐
            │     State (filesystem)       │
            │                              │
            │  .autoevolve/                │
            │   ├── archive.jsonl          │
            │   ├── strategy_notes.md      │
            │   ├── islands/               │
            │   │   └── island-N/current.py│
            │   ├── experiments/           │
            │   │   └── exp-NNNNN/         │
            │   │       ├── program.py     │
            │   │       └── result.json    │
            │   └── briefs/                │
            │       └── island-N.json      │
            └──────────────────────────────┘
```

The coordinator reads this state **only through `query.py` subprocess calls**.
It never touches files under `experiments/` or `islands/` directly. This is
the discipline that keeps the coordinator's context size constant regardless
of how many generations have run.

---

## Files in this repo

```
autoevolve/
├── README.md                    # this file
├── skills/
│   └── autoevolve/
│       └── SKILL.md             # coordinator instructions
├── agents/
│   └── evolve-worker.md         # worker subagent definition
├── scripts/
│   ├── init.py                  # one-time setup for a task directory
│   ├── query.py                 # the ONLY read path for the coordinator
│   ├── append.py                # append a result to the archive
│   └── worker_brief.py          # build a brief to pass to a worker
└── examples/
    └── autoresearch/            # pre-configured example: Karpathy's autoresearch task
        ├── eval.py              # substitutes candidate for train.py, runs uv run
        ├── autoevolve.config.json
        └── README.md            # deploy + run instructions for this example
```

---

## Setup (one-time)

The `SKILL.md` references the `evolve-worker` subagent by name. For Claude Code
to find it, you'll want to make the agent discoverable. Two options:

**Option A — project-local agents dir next to where you run Claude Code:**

```bash
mkdir -p ~/.claude/agents
ln -s /Users/kendreaditya/workspace/decision-frontier/autoevolve/agents/evolve-worker.md \
      ~/.claude/agents/evolve-worker.md
```

**Option B — copy the agent into your task directory:**

```bash
mkdir -p <task-dir>/.claude/agents
cp /Users/kendreaditya/workspace/decision-frontier/autoevolve/agents/evolve-worker.md \
   <task-dir>/.claude/agents/
```

Similarly, to invoke the skill as `/autoevolve` from any directory:

```bash
mkdir -p ~/.claude/skills
ln -s /Users/kendreaditya/workspace/decision-frontier/autoevolve/skills/autoevolve \
      ~/.claude/skills/autoevolve
```

(If you'd rather keep everything project-local, the skill will still work if
you tell Claude Code where to find it when invoked.)

---

## Quick start

```bash
# 1. Pick or create a task directory with a program you want to evolve.
#    It needs a baseline program file and an eval.py that runs it and prints
#    a parseable score line.
cd ~/workspace/decision-frontier/autoresearch

# 2. Write an eval.py if you don't have one (see "Task directory conventions"
#    below).

# 3. Initialize the autoevolve state directory.
python ~/workspace/decision-frontier/autoevolve/scripts/init.py

# 4. Inspect autoevolve.config.json and edit as needed. In particular:
#    - "baseline_file" — name of the program file
#    - "eval_command" — how to run the evaluator (use {program} placeholder)
#    - "score_regex" — how to parse the score from stdout
#    - "score_direction" — "minimize" or "maximize"
#    - "num_islands" — how many parallel populations
#    - "models" — LLMs the coordinator can choose for workers
#    - "time_budget_seconds" — per-experiment hard cap

# 5. Launch Claude Code in this directory and invoke the skill.
#    (How /autoevolve is invoked depends on how you installed the skill.)
```

Then watch the magic. The coordinator will:

1. Dispatch N workers in parallel (one per island)
2. Each worker mutates a parent, runs eval, returns a structured result
3. Coordinator appends results to archive.jsonl and updates strategy notes
4. Repeat forever until you interrupt

---

## Task directory conventions

Your task directory needs:

1. **A baseline program file** (any name, specified in config).
2. **`eval.py`** — you write this. It takes a program path (or a known file),
   runs the program, and prints a line matching `score_regex` somewhere in
   stdout. Example wrapper for autoresearch:
   ```python
   # eval.py
   import subprocess, sys
   prog = sys.argv[1]
   # autoresearch edits train.py in place, so copy the candidate there first
   subprocess.run(["cp", prog, "train.py"], check=True)
   r = subprocess.run(
       ["uv", "run", "train.py"],
       capture_output=True, text=True, timeout=360,
   )
   print(r.stdout)   # must contain "val_bpb=..."
   print(r.stderr, file=sys.stderr)
   ```
3. **`autoevolve.config.json`** — `init.py` creates a default; edit it to
   match your task.

---

## State file reference

### `.autoevolve/archive.jsonl`

Append-only. One JSON object per line. Written by `append.py`, read only by
`query.py`. The coordinator never reads this file directly.

Row schema:
```json
{
  "exp_id": "exp-00043",
  "parent_id": "exp-00031",
  "island": 2,
  "score": 2.783,
  "mutation_type": "diff",
  "model": "claude-haiku-4-5-20251001",
  "description": "Increased depth from 8 to 10",
  "reflection": "Depth scaling looks promising, try 12 next",
  "status": "ok",
  "stderr_tail": "",
  "timestamp": "2026-04-07T12:34:56.789+00:00",
  "generation": 17
}
```

### `.autoevolve/strategy_notes.md`

The coordinator's working memory. Readable and editable by the coordinator
every iteration. Bounded in size (prune as needed).

### `.autoevolve/islands/island-N/current.py`

The current best program for island N. Updated by `append.py` when an
experiment beats the island's previous best.

### `.autoevolve/experiments/exp-NNNNN/program.py` + `result.json`

Every experiment's program and evaluation result. Written by workers. Read
only by workers and by `query.py`. The coordinator never reads these directly.

### `.autoevolve/briefs/island-N.json`

The brief the coordinator hands to a worker. Written by `worker_brief.py`.
Read by the worker.

---

## Non-goals for v1

- No migration between islands (v2)
- No crowding-based archive replacement (v2)
- No bandit LLM selection — use fixed model list with simple escalation
- No async pipeline — each generation is synchronous (dispatch all, wait all)
- No webUI
- No cost tracking
- No cross-island combine mutations

---

## Where this sits on the spectrum

```
More Trust / Less Structure                    More Structure / Less Trust

autoresearch   autoevolve   nanofish   Claude Code   MiroFish   ShinkaEvolve   LangGraph
 (Karpathy)    (this)                  / Agent SDK              (Sakana AI)
```

`autoevolve` is between `autoresearch` (single loop) and `nanofish` (pipeline).
It has more structure than autoresearch (islands, archive, parent selection)
but less than nanofish (no multi-stage pipeline, no domain-specific tools).
It's the answer to the question: *what does ShinkaEvolve look like if its
orchestration were an LLM-reasoned skill instead of thousands of lines of
Python?*
