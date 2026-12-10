# ai-software-dev

AI Software Development Team (Multi-Agent System): a LangGraph-based multi-agent
system that turns a one-sentence software request into a tested Python function.

Design document: [`docs/ai-software-dev.md`](docs/ai-software-dev.md)

## Status

| Phase | Status |
|---|---|
| **0. Setup** | **Done** (`requirements.txt`, `.env` keys, provider ping, pre-commit, Docker) |
| **1. Sandbox (Docker)** | **Done** |
| **2. Graph skeleton (fake LLM)** | **Done** |
| **3. Real agents** | **Done**: 3a LLM layer, 3b agents, prompts and run aborts, 3c probe, 5 tasks end to end and tournament code. The real tournament run and the model choice were done in 6a. Last probe: 10 Dec 2026 (`structured_method` per model in `config.yaml`, design §9.4) |
| 6a. Benchmark tasks | Done except one review: the 6 tournament tasks (2 easy, 2 medium, 2 hard, 3 mutants each) are reviewed and pass `bench.tasks check`. Tournament run (108 runs, `benchmark/results/tournament.csv`): Developer `gpt-oss-120b` (tied with `deepseek-flash` at 100% on the hidden tests), QA Gemini Flash-Lite (91% of the mutants caught); winners in `config.yaml` (design §9.4, §9.5). All 20 tasks written (7 easy, 8 medium, 5 hard; 3 mutants each) and pass `bench.tasks check`; all 20 were used in the 6b run. Open: the human review of the hidden tests of tasks 010–020 (design §15.1) |
| **4. CLI + persistence** | **Done** (`python -m devteam run / resume / history / show / sandbox / models / bench`) |
| 5. Streamlit | Done: `streamlit run app/main.py`. 5a: summary strip, live graph, step feed, workspace tabs for spec approval, code, tests, verification and result with zip. 5b: Diff tab (changes per round), Prompts tab (full prompt and answer of every LLM call, logged under `runs/<run_id>/llm/`), History page. UI revision (8 Dec 2026): light theme, welcome card, agent cards, progress row, step avatars, "Download report" in the Result tab |
| **6b. Benchmark run** | **Done** (5 Dec 2026): 300 runs (20 tasks × 5 configurations × 3 repetitions) in `benchmark/results/bench.csv`; tables in `benchmark/results/summary.md`, chart with error bars in `benchmark/results/bench_chart.png` (`python tools/bench_report.py`). Runs passing every hidden test: B0 97%, B1 87%, F-noex 92%, F-see 87%, F 90%; F beats F-see on 7 tasks, loses on 3 (sign test p = 0.34). Results, setup and limitations in design §15.6 |
| 7. Polish | In progress: Analyst prompt, next model after an invalid answer, `sandbox demo`, CI, re-run tooling, architecture section done. **Benchmark re-run done** (10 Dec 2026): B0, B1 and F, 180 runs, no aborts (6b: 14 in the same configurations); runs passing every hidden test B0 98%, B1 100%, F 100%; F vs B0 1–0–19 (p = 1.0), so the tasks are at the ceiling. Files in `benchmark/results/rerun/`, results and limitations in design §15.7. Open: the clean-machine check, the demo rehearsal, the report |

## Architecture

```mermaid
flowchart TD
    U([Request]) --> A[Analyst<br/>LLM]
    A --> R{Spec approval}
    R -- revise --> A
    R -- approve --> D[Developer: write code<br/>LLM]
    R -- approve --> Q[QA: write tests<br/>LLM, never sees the code]
    R -- approve --> E[Example tests<br/>generated in code]
    D --> V
    Q --> V
    E --> V
    V[Verification in Docker<br/>syntax, imports, ruff, mypy, pytest] --> X{Router<br/>plain Python}
    X -- all passed --> F([solution.py, tests, SPEC.md, report.json])
    X -- code error --> DF[Developer: fix] --> V
    X -- test error or dispute --> QF[QA: fix] --> V
    X -- "3 rounds or no progress" --> F
```

A run is a fixed LangGraph state machine (`graph.py`); no agent decides the next step.

1. **Analyst** turns the one-sentence request into a `Spec`: function name and signature,
   parameters, edge cases, 3-10 examples, assumptions, allowed imports. The user approves
   it or asks for changes (CLI prompt or the Spec tab).
2. **Developer** and **QA** work in parallel from the spec only. QA never sees the code
   (`ports.py` enforces this), so the tests are an independent check. The spec's
   examples also become `test_examples.py` without an LLM.
3. **Verification** runs everything in a Docker container with no network, a read-only
   root file system, memory/CPU/process limits, a non-root user and no host folder
   (`execution/`). Stages: syntax, imports, `ruff`, `mypy --strict`, pytest.
4. **Router** (`routing.py`) reads the report: a failing code stage goes to the Developer,
   a broken test to QA; the Developer can dispute a test it thinks is wrong, and a test
   whose second dispute is rejected becomes `contested` and no longer counts. At most 3
   fix rounds, a stop when nothing improves, and the best attempt is kept.
5. **Finalize** writes the output folder and the zip, with the token usage and the models.

Every agent answers in a Pydantic schema (`schemas.py`). A broken answer gets one repair
call; if it stays broken, the next model of that role's chain takes over. Each role has a
chain of models from different providers (`config.yaml`), with rate limits, a daily quota
and a token budget per run (`llm/`); the Developer and QA never use the same model family
in one run. The CLI and the Streamlit page drive the same `session.py`, and the
SQLite checkpoint lets a paused or interrupted run continue. The full design, the
benchmark and its results are in [`docs/ai-software-dev.md`](docs/ai-software-dev.md).

## Setup

Requirements: Python 3.12 or newer and Docker Desktop (WSL2 backend on Windows).
Every Python dependency is listed in [`requirements.txt`](requirements.txt).

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows
source .venv/bin/activate         # Linux / macOS
python -m pip install -r requirements.txt
```

Or, with conda instead of a venv:

```bash
conda create -n ai python=3.12
conda activate ai
python -m pip install -r requirements.txt
```

Always call tools through `python -m ...`. On Windows, Smart App Control / App Control
policies may block the `pip.exe`, `pytest.exe` and similar launchers inside `.venv\Scripts`,
while `python -m pip` and `python -m pytest` work.

Build the sandbox image once (Docker Desktop must be running):

```bash
python -m devteam.execution.sandbox build    # build the image (a few minutes the first time)
python -m devteam.execution.sandbox check    # check Docker and the image
```

API keys: copy `.env.example` to `.env` and fill in the keys you have. Groq, NVIDIA NIM and
Gemini are free (design §9.2); DeepSeek and Mistral are paid and optional (Mistral no longer
has a free API tier). `.env` is in `.gitignore`; never commit it. A key left empty means that
provider is not used.

```bash
copy .env.example .env               # Windows
cp .env.example .env                 # Linux / macOS
python -m devteam.llm.ping           # one short request to every provider whose key is set
python -m devteam.llm.check          # one short request per role, through its fallback chain
```

`ping` covers Groq, Mistral (paid, optional), NVIDIA NIM, Gemini and DeepSeek (paid, optional). It prints one
row per provider (`OK`, `FAIL`, or `SKIPPED` when the key is not set) and exits with a non-zero
code if a configured provider fails.

Install the git hooks once. They run `ruff` and `mypy` from the active environment,
so activate it before committing:

```bash
python -m pre_commit install
```

## Usage

```bash
python -m devteam run "a function that returns the n-th Fibonacci number"   # with spec approval
python -m devteam run "..." --yes                    # no spec approval
python -m devteam run "..." --out ./output --max-attempts 5 --show-code
python -m devteam resume <run_id>                    # continue a paused or interrupted run
python -m devteam history                            # past runs
python -m devteam show <run_id> --code --events      # details of one run
python -m devteam show <run_id> --llm                # the run's LLM calls (model, method, tokens, time)
python -m devteam sandbox build | check
python -m devteam sandbox demo                       # bad programs live in the sandbox (--all: all nine)
python -m devteam models ping | check | probe
python -m devteam bench tasks check
python -m devteam bench tournament --role developer --models deepseek:deepseek-flash --reps 3
python -m devteam bench run --configs B0 B1 F F-noex --reps 3   # benchmark run (design §15.2)
python -m devteam bench run --summary                # summary of the rows already written
```

`run` shows every step as it happens. With spec approval (the default) it stops after the
Analyst, shows the specification (signature, parameters, edge cases, examples, assumptions)
and asks: approve, revise (type what should change), or quit and resume later. Every run is
stored under `runs/<run_id>/`: `run.json` (what `history` lists), `events.jsonl`, `llm/`
(one JSON file per LLM call: messages sent, raw answer, parsed output or error, model,
fallbacks, tokens, time; API keys are masked and request headers are never stored), and
`output/` with `solution.py`, `test_solution.py`, `test_examples.py`, `SPEC.md` and
`report.json`, plus the same files as `<run_id>.zip`. A run id prefix is enough for `show`
and `resume`. `devteam ...` works as well once installed, but Windows Smart App Control may
block the `devteam.exe` launcher; `python -m devteam ...` always works. Runs use real API
quota.

### Web page (Streamlit)

```bash
python -m streamlit run app/main.py          # from the project folder; opens http://localhost:8501
```

The sidebar starts runs: type a request, leave "Require spec approval" on (or off, like
`--yes`) and press Run; "New run" clears the page. It also shows the id and request of the
run on screen. The page itself has three parts:

- **Summary strip**: status (running, waiting for approval, passed, failed, contested,
  paused), fix rounds used (e.g. 1/3), tokens, time ("LLM time" under it when only the
  model time is known, e.g. after a reload) and one line per role with the models used
  (`QA · model-a → model-b` after a fallback; provider names in the tooltip).
- **Graph**: the nodes and edges of the LangGraph graph, colored by state (gray waiting,
  blue running, green done, red error, yellow waiting for approval). Edges the router took
  back into the loop carry a counter: `fix ×2` for fix rounds of the Developer or QA,
  `dispute ×1` for a disputed test sent from the Developer to QA, `revise ×1` for a spec
  revision. Nodes only report when they finish, so the running node is worked out from the
  last finished one and the state. The early exits to Finalize (an abort) are drawn
  faint and only stand out once a run took one.
- **Two columns**: on the left the steps, one line per event (icon, agent, short message,
  time), each a collapsible block with the agent's input and output; on the right the
  workspace tabs: Spec, Code, Tests, Verification (stage by stage, test table, error
  output), Diff, Prompts and Result (zip download, tokens, time, models).
- **Diff**: one entry per round (round 0 is the first draft), picked from a list that
  starts at the latest round. Its title says who changed what and why, e.g.
  `Round 1 · QA fix (after: lint failed)`, and every changed file is shown as a unified
  diff against its previous version. Rounds are read from the checkpoint history, so older
  runs have them too.
- **Prompts**: one collapsible panel per LLM call (first answer and repair call
  separately): model, structured output method, tokens, time, the models tried before it,
  then the full system and user messages and the raw answer. Runs from before the call
  log show "No LLM log for this run".

With approval on, the run stops after the Analyst: the strip and the graph turn yellow, and
the Spec tab shows Approve, or a text box and Revise. The run id is kept in the URL
(`?run=<run_id>`), so reloading the page draws the same run from the checkpoint; a run that
stopped half way (for example, a click while it was streaming stops the stream) shows a
Continue button. Runs are the same as on the command line: they are stored under `runs/`
and `python -m devteam history` / `resume` see them. The **History** page (sidebar menu) lists
the same runs as `devteam history` in a table (id, time, status, rounds, tokens, time,
request, models) with a status filter; "Open" shows the chosen run on the Run page
(`?run=<run_id>`). `DEVTEAM_CONFIG` selects another `config.yaml`. The page opens in the
light theme of `.streamlit/config.toml`; colors, spacing and icons come from
`src/devteam/ui/theme.py`, which also writes that file (`theme.config_toml()`, and
`theme.config_toml(theme.DARK)` for the dark alternative).

## Development

```bash
python -m pytest -q                # tests (Docker tests are skipped if Docker/the image is missing)
python -m pytest -q -m docker      # only the sandbox security tests
python -m ruff check src tests app # lint
python -m mypy                     # type check (--strict)
python -m mypy app                 # type check of the Streamlit pages
python -m pre_commit run --all-files   # the same lint + type checks as the git hook
python -m devteam.testing.demo     # show the flow in the terminal with fake agents
python -m devteam.agents.smoke "a function that returns the n-th Fibonacci number"
python -m devteam.llm.probe        # structured output method per model x schema (real quota)
python -m devteam.bench.tasks check                       # check the benchmark tasks (Docker)
python -m devteam.bench.tournament --role developer --models deepseek:deepseek-flash --reps 3
python -m devteam.bench.run --configs F --tasks 001 002 --reps 1
python tools/bench_report.py       # Phase 6b tables (summary.md) and chart (bench_chart.png) from bench.csv
python tools/bench_rerun.py --dry-run   # Phase 7 re-run plan (B0, B1, F; design §15.7); without --dry-run it runs
```

CI (`.github/workflows/ci.yml`) runs ruff, `mypy --strict`, the sandbox image build and the
whole test suite, the Docker acceptance tests included, on every push to `main` or `dev` and
on pull requests. It uses no API keys.

`devteam sandbox demo` runs the bad programs of design §8.5 (endless loop, fork bomb, network,
`rm -rf /`, 1 GB of memory or disk, ...) inside the real sandbox and prints for each what it
tries, the stage that stopped it and the report line that shows why. The acceptance tests in
`tests/test_sandbox_security.py` run the same list.

`tools/bench_rerun.py` repeats the Phase 6b setup for B0, B1 and F: one process per Groq key
(`GROQ_API_KEY_1`, `GROQ_API_KEY_2`, ... in `.env`; five keys keep each under Groq's daily
limit), each with its own quota file and CSV under `runs/rerun/`. Started again, it continues
where it stopped. The report goes to `benchmark/results/rerun/`; to rebuild it from the CSV
without running anything, `python tools/bench_report.py runs/rerun/bench_1.csv --out
benchmark/results/rerun --title "Phase 7 re-run"` (one CSV per process).

`devteam.agents.smoke` is the older developer command for one run without spec approval and
without storing anything; `python -m devteam run "..." --yes` does the same and keeps the run.

`devteam.llm.probe` asks every configured model (alone, without the fallback chain) for the
three agent schemas with the agents' real prompts, trying `json_schema`, `function_calling`
and `json_mode` in that order; a method works when both tries pass the schema and the agent
checks. It prints a model x schema table and appends one row per try to
`runs/probe/<date>.csv`. The working method goes into `config.yaml` by hand
(`structured_method`). Options: `--models`, `--schemas`, `--tries`.

`devteam.bench.tournament` runs candidate models in one role (`developer` or `qa`) on the
benchmark tasks, with the other roles pinned to one model each (`--fixed analyst=KEY`), and
scores the final code against the hidden tests (QA: also against the mutants). Rows go to
`benchmark/results/tournament.csv`; the same command continues where it stopped (it stops on
429/5xx/timeouts; a run the candidate itself fails, e.g. with a 400 or the length limit, is
written as `aborted` and scored). The task
format is in design §15.1; `--tasks-dir` points at another task folder.

`devteam.bench.run` is the Phase 6b benchmark: every configuration of design §15.2 runs every
task `--reps` times (default 3), with every role's full fallback chain and in benchmark mode
(the task's signature forced on the Analyst, no spec approval). The final code is scored
against the hidden tests and one row per run goes to `benchmark/results/bench.csv`; the same
command continues where it stopped (it stops on 429/5xx/timeouts; any other abort is written
as `aborted` and scored). It runs repetition by repetition, so a stop leaves every
configuration with the same tasks done. The summary gives per configuration the share of
tasks passing every hidden test (mean ± std over the repetitions), the share of hidden tests
passed, how often the system reported a pass, and the self-deception rate (reported passes
that fail a hidden test, §15.5). Options: `--configs`, `--tasks`, `--reps`, `--out`,
`--summary`. Implemented so far: `F`, the full system, and `B0`, the baseline: one call to
the Developer role's chain with only the request and the signature (no spec, no tests, no
fix loop; `agents/baseline.py`, prompt `prompts/baseline_write.md`). B0 never tests its
code, so its "own pass" and self-deception columns show `-`. `B1` is a single agent on the
same chain that writes the code and its tests from the request and the signature, gets them
verified with the same stages as F (syntax, lint, `mypy --strict`, pytest) and fixes either
file from the full report, for at most `max_attempts` rounds with the same stagnation stop
and best-attempt rule (`agents/solo.py`, prompts `solo_write.md` and `solo_fix.md`; no spec,
no example tests, no second agent). The runner still expects `test_examples.py`, so B1 sends
a one-test placeholder that is left out of every count. `F-noex` is F with
`workflow.example_tests: false` (default `true` in `config.yaml`): the spec keeps its
examples, but they are not run as `test_examples.py`; the same placeholder takes its place.

The sandbox image is `devteam-sandbox:2`. It is labeled with a hash of the Dockerfile and
`runner.py`; whenever either changes, `check` (and every run) reports the image as out of
date. Rebuild it with `python -m devteam.execution.sandbox build`.

## Code layout

| Module | Purpose |
|---|---|
| `schemas.py` | Agent outputs and the verification report (Pydantic) plus contract validators |
| `state.py` | Shared graph state (`DevState`) |
| `ports.py` | Agent and sandbox interfaces; this is where "QA never sees the code" is enforced structurally |
| `routing.py` | Router, stagnation check, best-attempt score, dispute arbitration (pure functions) |
| `graph.py` | Wires the nodes and edges, sets up the checkpointer |
| `cli.py`, `__main__.py` | The `devteam` command line (`typer` + `rich`) |
| `session.py` | Runs a request through the graph for any interface: live events, spec approval callback, pause and resume |
| `store.py` | A run's files under `runs/`: `run.json`, `events.jsonl`, `llm/` call log, output folder and zip |
| `ui/` | Logic of the Streamlit page without Streamlit: run flow (start, pause at approval, resume), graph view (node states, loop counters, DOT text from the compiled graph), layout (summary strip, step feed, workspace tabs), panel contents from events and state, round diffs, LLM call panels and history rows |
| `app/` (outside the package) | The Streamlit app: `main.py` (entry point and page menu), `run.py` (Run page), `history.py` (History page); they only draw what `session.py` and `ui/` give them |
| `policy.py` | Import rule for generated code, shared by the agents' checks (the runner keeps a copy) |
| `nodes/` | Graph nodes that connect the agents and the sandbox to the state |
| `execution/` | Sandbox (Docker + subprocess fallback), the in-container runner and its Dockerfile, report parsing, example test generator, failing test sources, the live sandbox demo (`demo.py`) |
| `settings.py` | `config.yaml` settings and the API keys from `.env` |
| `llm/ping.py` | One test request per configured provider (Phase 0 check) |
| `llm/factory.py` | Builds the chat models from `config.yaml` and walks each role's fallback chain (retries, family rule); can pin a role to one model |
| `llm/rate_limit.py`, `llm/quota.py`, `llm/usage.py` | Per-model request/token buckets, daily quota in `runs/quota.sqlite`, per-run token budget |
| `llm/check.py` | One short request per role through its chain, prints the real token usage |
| `llm/probe.py` | Structured output probe: the working method per model and schema |
| `llm/calllog.py` | Writes every agent call to `runs/<run_id>/llm/` with API keys masked |
| `llm/runs.py` | Finds the run's context (token budget, Developer/QA families) by run id; rebuilds it from the state after a restart |
| `agents/` | Analyst, Developer and QA on top of the model factory: prompt, structured output, checks, one repair call per model and then the next model (`base.py`); `wiring.py` builds the real `Deps`; `smoke.py` is the developer smoke run |
| `prompts/` | The agents' prompts (English, `string.Template` variables), loaded as package data |
| `bench/` | Benchmark task format and loader (`tasks.py`), hidden-test and mutant scoring (`scoring.py`), model tournament (`tournament.py`), benchmark run over the configurations (`run.py`) |
| `testing/` | Scripted fake agents and sandbox, demo |
