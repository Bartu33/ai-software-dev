# P03 — ai-software-dev: AI Software Development Team (Multi-Agent System)
## Architecture Design and Development Plan

| | |
|---|---|
| **Project / repository name** | `ai-software-dev` |
| **Version** | 1.19 (10 December 2026): results of the Phase 7 benchmark re-run (B0, B1, F; 180 runs, no aborts), demo scenario and status updated (changes in §2.1) |
| **Previous versions** | 1.18: Phase 7 started: live sandbox demo command, CI on GitHub Actions, the plan and tooling of the benchmark re-run, demo scenario updated, README architecture section. 1.17: Analyst prompt and `json_mode` instructions against the `Spec` failures; the next model of the chain is tried when an answer stays invalid after the repair call. 1.16: structured output methods after the probe of 10 Dec; Phase 5 UI revision documented; phase status updated. 1.15: Analyst chain reordered after the probe of 6 Dec; short message when Docker is not reachable. 1.14: Phase 6b benchmark run and results. 1.13: F-see configuration for the Phase 6b benchmark; pre-commit from git GUIs. 1.12: Phase 6a model tournament run, model choice per role. 1.11: Phase 5b Diff and Prompts tabs, LLM call log, History page. 1.10: Phase 5a Streamlit main page and its layout. 1.9: review fixes after merging Phase 0 and 3, Phase 6a tournament tasks, Phase 4 CLI. 1.8: Phase 3c structured output probe, benchmark task format, tournament code. 1.7: Phase 3b real agents, prompts, run aborts; family rule per run refined. 1.6: Phase 3a LLM layer (model factory, rate limits, daily quota, run budget); current model ids. 1.5: Phase 0 tooling (API keys from `.env`, provider ping, pre-commit). 1.4: Phase 1 (Docker sandbox) implemented. 1.3: English code base, `requirements.txt`. 1.2: review fixes, sandbox holes closed, UI decision. 1.1 (22 November 2026): provider-agnostic LLM layer |
| **Target delivery** | Working prototype + demo, by ~22 December 2026 at the latest |
| **Platform** | Windows + Docker Desktop (WSL2 backend) |
| **Language** | Python 3.12 |
| **Orchestration** | LangGraph |
| **Interfaces** | CLI (`typer` + `rich`) + Streamlit (demo); rationale in §10.3 |
| **LLM** | Provider-agnostic. Free pool: Groq + NVIDIA NIM (+ Gemini Flash-Lite as fallback). Paid options: DeepSeek V4 Flash (very cheap) / Mistral (its free API tier was removed) / Claude Sonnet 5.5 (highest quality). The choice per role was made by the model tournament in Phase 6a (§9.4, §9.5) |

---

## 0. One-paragraph summary

The user types a one-sentence software request. The system runs it through a **fixed state machine (LangGraph)**. First an **Analyst** agent turns the request into a structured specification, which the user approves. Then the **Developer** writes the code and **QA** writes the tests, **independently and in parallel**. QA never sees the code. Code and tests are verified in a **Docker container** with no network and limited resources: syntax → lint → type check → pytest. If something fails, a deterministic **router** sends the work back to the Developer or to QA depending on where the error came from. At most **3 fix rounds** are allowed. In the end the user downloads a tested `solution.py`, its tests, the specification and a run report. System quality is measured with a **benchmark** that contains hidden, human-written tests and **runs every task several times**.

---

## 1. Goals and scope

### 1.1 In scope (v1)
- A single Python module (`solution.py`): **one main public function** plus any helper functions.
- Python standard library only (v2 may add a few whitelisted packages).
- Input: a one-sentence request in Turkish or English.
- Output: a zip containing `solution.py`, `test_solution.py`, `test_examples.py`, `SPEC.md` and `report.json`.
- Two interfaces: **CLI** (daily use) and **Streamlit** (demo).

### 1.2 Out of scope (v1)
- Multi-file projects, class hierarchies, code that needs web/DB/file system/network access.
- Free-form conversation between agents. No agent picks the next step; the graph always decides the flow.

### 1.3 Success criteria
1. For **≥ 80%** of the benchmark tasks the generated code passes the **hidden human tests** (each task runs 3 times; mean and standard deviation are reported; §15).
2. The full system is measurably better than a single LLM call (baseline).
3. Malicious or buggy code (infinite loop, network access, file deletion, fork bomb, filling the disk/log) cannot harm the host machine.
4. Using only free APIs, a single run typically finishes in under 2 minutes.

---

## 2. Changes from the first draft (Gemini)

| # | First draft | This design | Why |
|---|---|---|---|
| 1 | QA writes tests after seeing the code | QA sees **only the specification** and works in parallel with the Developer | A QA that sees the code writes tests that accept buggy behavior as "correct" |
| 2 | Errors always go to the Developer | Routing depends on where the error comes from; the Developer can raise a **reasoned dispute** against a test | The test itself may be wrong; otherwise attempts are wasted |
| 3 | `subprocess` is considered "safe" | Tests run inside **Docker**: no network, no root, memory/CPU/PID limits, timeouts | `subprocess` alone provides no isolation |
| 4 | Function name/signature is free-form | The Analyst fixes the **interface contract** (`solution.py`, function name, signature) | Name/signature mismatch is the most common failure |
| 5 | Agent outputs are free text | All agent outputs are structured with **Pydantic schemas** | Extracting code from Markdown with regexes is fragile |
| 6 | Pytest runs directly | Syntax, `ruff` and `mypy` run first (no LLM needed) | Some errors are caught for free, instantly |
| 7 | The specification is used as is | The user **approves** the specification (LangGraph `interrupt`) | A misunderstood request is the most expensive error |
| 8 | Claude 3.5 hard-coded | Each role gets its own **provider + model** in the config; chosen by measurement | Cost, rate-limit spreading and provider independence |
| 9 | — | Tests **generated in code (no LLM)** from the examples in the spec | Examples the user approved are treated as "definitely correct" |
| 10 | — | Stagnation detection, keeping the best attempt, token counter | Avoid waste, and return something useful even on failure |
| 11 | — | Benchmark with hidden tests and ablation experiments | Quality is measured, not claimed |

### 2.1 Change log

**v1.18 → v1.19 (benchmark re-run done)**

| # | Change | Section |
|---|---|---|
| 1 | The re-run of §15.7 was done on 10 Dec 2026: B0, B1 and F, 20 tasks × 3 repetitions, 180 runs, no aborts (Phase 6b: 14 aborts in the same three configurations). Runs passing every hidden test: B0 98%, B1 100%, F 100%. F vs B0 1–0–19 (p = 1.0): success criterion 2 is still not shown, but F no longer trails B0. Results, the model mix (one Groq key, so DeepSeek answered most Developer calls) and the limitations in §15.7 | §15.7 |
| 2 | `tools/bench_report.py`: the Wilson interval is clamped so that it always contains the observed rate. With 60 of 60 runs passing, float rounding put the upper bound a hair below 1.0 and matplotlib refused the negative error bar. `tools/bench_rerun.py` returns 2 when the report step fails, instead of 0 | §15.7 |
| 3 | Demo scenario step 4 and the phase status use the re-run results | §16, §18 |

**v1.17 → v1.18 (Phase 7 started)**

| # | Change | Section |
|---|---|---|
| 1 | `python -m devteam sandbox demo [PROGRAM ...] [--all]` runs the §8.5 bad programs live in the real sandbox (default: infinite loop, network, `rm -rf /`; about a minute) and prints for each what it tries, the stage that stopped it, the report line that shows why, and CONTAINED / NOT CONTAINED. The list of bad programs moved to `execution/demo.py`; the acceptance tests use the same list and the same run function, so the demo shows exactly what the tests check | §8.5, §18 |
| 2 | CI on GitHub Actions (`.github/workflows/ci.yml`, on push to `main`/`dev`, pull requests and by hand): ruff, `mypy --strict` (`src` and `app`), the sandbox image build and `sandbox check`, then the whole pytest suite including the Docker acceptance tests. The `check` step fails the job if Docker or the image is missing, so the Docker tests cannot pass by being skipped. No API keys are used | §14, §17 |
| 3 | Benchmark re-run planned (§15.7): B0, B1 and F, 20 tasks × 3 repetitions (180 runs), with the changes since Phase 6b (working Developer fallbacks, next model after an invalid answer, Analyst prompt). `tools/bench_rerun.py` repeats the 6b setup (one process per Groq key with its own quota file and CSV, Gemini's 15 requests/min split) and writes the report to `benchmark/results/rerun/`; `tools/bench_report.py` got `--out` and `--title`, so the Phase 6b files are not overwritten | §15.7 |
| 4 | Demo scenario step 3 uses `sandbox demo`; step 4 no longer promises a B0 → B1 → F increase: it tells the results as measured, B0's ceiling effect included | §18 |
| 5 | README: an architecture section (flow, roles, verification, safety, persistence) | §16 |

**v1.16 → v1.17 (Analyst `Spec` failures and invalid outputs, §15.6)**

| # | Change | Section |
|---|---|---|
| 1 | The 9 Analyst aborts of the Phase 6b run all came from Groq `gpt-oss-20b`, then the first Analyst model, after its repair call. `bench.csv` keeps only the first 300 characters of the message, so the validation error itself is not stored; the answers that are visible start as valid JSON, and five of them use the schema's name `Spec` as their `title`. The probes show two forms of the failure: the model answers with the JSON schema instead of the specification (`gpt-oss-20b`, 6 Dec), and `expected` is sent as a JSON number instead of a string with Python source (Nemotron, 10 Dec: `examples.0.expected Input should be a valid string`). The chain itself was already changed in v1.15 (`gpt-oss-20b` last) and v1.16 (`gpt-oss-120b` with `function_calling`) | §9.4, §15.6 |
| 2 | Analyst prompt: `call`, `expected` and `raises` are strings with Python source, also for numbers, booleans and None (`"3"`, `"True"`, `"None"`), tuples stay tuples and strings are quoted; two examples are written out as JSON (one with `expected`, one with `raises`, the other field null); `title` is a short name for people; the answer is the filled-in specification, never the schema or a description of the fields. A test checks that the written examples are valid `Example` objects | §4.1 |
| 3 | `json_mode` instructions (`SchemaInstructions`, used by `gpt-oss-20b`, DeepSeek and the QA `gpt-oss-120b` entry): after the schema, "fill in the values of the fields; do not repeat the schema itself or its keys such as `properties`, `type` or `$defs`" | §9.5, §9.8 |
| 4 | An answer that is still invalid after the repair call no longer aborts the run at once: that model is dropped and the next model of the role's chain starts again from the original messages (without the rejected answers), again with one repair. The run aborts with `AgentOutputError` only when no model is left. 15 of the 24 Phase 6b aborts were of this kind (9 Analyst, 6 Developer or solo agent), and the chain was never asked for another model. There is still no repair loop on one model; the chain length bounds the calls (at most 2 per model) and `token_budget_per_run` still applies. It applies to every agent, the B0/B1 baselines included, so the configurations stay comparable; the Phase 6b results were measured before it | §9.8, §15.6, §17 |
| 5 | Family rule (§9.4): the family of a dropped model is released for the partner role unless an earlier call of the run already used it; dropped models are listed in the call's attempts as `skipped` ("invalid output after the repair call") | §9.4 |

**v1.15 → v1.16 (probe of 10 Dec 2026, UI revision, phase status)**

| # | Change | Section |
|---|---|---|
| 1 | Probe of 10 Dec 2026 (`runs/probe/2026-12-10.csv`, every provider with a key: Groq, Gemini, DeepSeek, NVIDIA NIM). Groq `gpt-oss-120b` failed `Spec` with `json_schema` (it passed on 6 Dec) and passed with `function_calling`, as on 28 Nov; the Analyst entry now uses `function_calling` | §9.4, §13 |
| 2 | NIM Nemotron: `json_schema` returned cut-off code (`CodeArtifact`) or hit the length limit (`TestArtifact`); `function_calling` passed both. The Developer and QA entries now use `function_calling`, and the Developer entry gets `max_tokens` 8000 (4000 hit the length limit in 11 of 18 tournament runs). Nemotron still returns no valid `Spec` and stays out of the Analyst chain | §9.4, §13 |
| 3 | The NVIDIA key is set and DeepSeek answers again (both pass `python -m devteam models ping`), so the Developer chain has working fallbacks after `gpt-oss-120b`. DeepSeek passed all three schemas with `json_schema` on 10 Dec; its entry keeps `json_mode`, which passed on 28 Nov. The Phase 6b results (§15.6) were measured without these fallbacks | §9.4, §15.6 |
| 4 | Phase 5 UI revision (8 Dec 2026): light main theme with the brand color of the logo; colors, type, spacing and icons in `ui/theme.py`, which also generates `.streamlit/config.toml` (dark palette kept as an alternative); welcome card with the logo, the three agents and example requests; agent cards with avatar, state and model (`ui/team.py`, read from `graph_view.node_states()`); a progress row Spec → Approval → Code + tests → Verify → Result; agent avatar or logo next to each step of the feed (`ui/avatars.py`); a "Download report" button in the Result tab that builds `report-<run_id>.md` from the stored run without a model call (`ui/report.py`); pictures in `app/assets/` | §10.2, §12 |
| 5 | Phase status: Phase 0 and Phase 3 marked done. Phase 6a: all 20 tasks and the tournament are done; the human review of the hidden tests of tasks 010–020 is still open. Phase 5: 5a, 5b and the UI revision are done; its exit criterion (the demo scenario through the UI) is checked in the Phase 7 demo rehearsal | §16 |

**v1.14 → v1.15 (Analyst chain after the probe of 6 Dec 2026)**

| # | Change | Section |
|---|---|---|
| 1 | Probe of 6 Dec 2026 (`runs/probe/2026-12-06.csv`, all four providers with a key): Groq `gpt-oss-20b` no longer passes `Spec` with `json_schema` (it answers with the JSON schema itself) or `function_calling` (400 "Tool call validation failed"); only `json_mode` works. It was the Analyst's first model with `json_schema`, which explains the Analyst 400s and the 9 Analyst aborts of the 6b run (§15.6), aborts that only hit F, F-noex and F-see (B0 and B1 have no Analyst). New Analyst chain: Groq `gpt-oss-120b` (`json_schema`, passed every schema) → Gemini Flash-Lite (`json_schema`) → `gpt-oss-20b` (`json_mode`). Other findings: Gemini and `gpt-oss-120b` pass every schema with `json_schema`; DeepSeek passes `Spec` only with `function_calling`; Nemotron still fails `Spec` | §9.4, §13 |
| 2 | `devteam run` / `resume` and the Streamlit page print one line ("Cannot reach Docker. Start Docker Desktop and try again.", image missing or out of date) instead of a traceback when the sandbox is not usable | §8.4, §10 |

**v1.13 → v1.14 (Phase 6b: benchmark run and results)**

| # | Change | Section |
|---|---|---|
| 1 | Phase 6b done: 300 runs (20 tasks × 5 configurations × 3 repetitions, ~1.7M tokens, ~1.7 h of run time) in `benchmark/results/bench.csv`; results, setup and limitations in §15.6 | §15.6, §16 |
| 2 | The run used five parallel `bench run` processes, one Groq account key each, each with its own `llm.quota_db` and CSV (4 tasks per process), and Gemini limited to 3 requests/min per process (15 in total). No NVIDIA key (Nemotron skipped in every chain) and no DeepSeek balance (402), so Developer = `gpt-oss-120b` and QA = Gemini in every run; checked row by row | §15.4, §15.6 |
| 3 | `tools/bench_report.py` merges the CSVs into `bench.csv` and writes `summary.md` (per-configuration table, per-task k/3, sign tests, failure types) and `bench_chart.png` (error bars: Wilson 95% interval); `matplotlib` added to `requirements.txt` | §15.5, §15.6 |
| 4 | Benchmark repetitions settled at 3 | §19 |

**v1.12 → v1.13 (Phase 6b: F-see)**

| # | Change | Section |
|---|---|---|
| 1 | F-see implemented: `python -m devteam bench run --configs F-see`. `workflow.qa_sees_code` (off by default, on only in F-see) runs QA after the Developer and passes the Developer's code to QA's first draft and to every QA fix round, through the `qa_write_see` / `qa_fix_see` prompts. They differ from F's prompts only in showing the code (the rules are identical, a test checks it), so F vs F-see changes one variable. In F the nodes never pass the code and `QAFixContext` still has no code field | §2, §4.3, §7, §15.2 |
| 2 | Pre-commit hooks run through `tools/venv_run.py`, which uses the active virtual environment or the repository's `.venv` instead of whatever `python` a git GUI finds ("No module named ruff" when committing from GitHub Desktop) | §14 |
| 3 | A Streamlit layout test gave its events clock timestamps and expected them in input order; created back to back they tie on Windows but not on Linux. The test now sets the order explicitly | — |

**v1.11 → v1.12 (Phase 6a: tournament run and model choice)**

| # | Change | Section |
|---|---|---|
| 1 | Human review of the 6 tournament tasks: every hidden test checks behavior the request states; the difficulty mix (2 easy, 2 medium, 2 hard) and the mutants (one realistic bug each) stay as they are; `bench.tasks check` passes | §15.1 |
| 2 | Tournament rule: a run the candidate itself ends with an error that waiting does not fix (400 "Failed to generate JSON", length limit, invalid output after the repair call) is written as `aborted` and scored (hidden 0, or no mutant score without tests). Before, every `all_models_failed` stopped the tournament and the same command tried the run again, which hid such failures. A 429/5xx/timeout still stops it; a run ended by a pinned partner is tried again (3 tries, then stop). `AllModelsFailed.transient` and `Abort.transient` carry the difference; the summary has an `aborted` column | §9.5 |
| 3 | Tournament run: Developer and QA, 3 candidates each × 6 tasks × 3 repetitions (108 runs, ~716K tokens). Analyst pinned to Gemini Flash-Lite (`gpt-oss-20b` failed about half of its Spec calls with a 400 in the logs, and a pinned role has no fallback); in the Developer tournament QA is pinned to Gemini as well, so Nemotron is not skipped by the family rule | §9.5 |
| 4 | Model choice: Developer `gpt-oss-120b` → `deepseek-flash` → Nemotron (the two leaders tied at 100%, the free one goes first, §19); QA Gemini Flash-Lite → `gpt-oss-120b` → Nemotron. The Analyst is unchanged | §9.4, §13, §19 |
| 5 | Capacity plan for Phase 6b recalculated from the measured tokens per run (~7K instead of the assumed ~20K); options listed, no decision | §15.4 |

**v1.10 → v1.11 (Phase 5b: Diff and Prompts tabs, LLM call log, History page)**

| # | Change | Section |
|---|---|---|
| 1 | LLM call log: every agent call (the first answer and the repair call separately) is written to `runs/<run_id>/llm/<seq>-<node>.json` by `llm/calllog.py`, hooked into `agents/base.LLMAgent._ask` (the agents get an optional `CallLog`; `build_deps` passes one). A record holds the node, role, fix rounds before the call, the model that answered, its provider and `structured_method`, the models tried before it (fallbacks), the messages sent, the raw answer (text, tool calls, finish reason), the parsed output, the problems that triggered a repair or the error when no model answered, tokens, the model's latency and the wall time with retries. `RunStore.write_llm_call` numbers the files (lock + exclusive create, so the parallel branches never share a number). Request headers and response metadata are not stored; every API key value and anything shaped like a provider key is replaced with `***` before a record is written. A failed write never stops the run. `RunScope` carries the fix round for the record. `devteam show <run_id> --llm` lists the calls | §10.1, §11 |
| 2 | The Streamlit app has a page menu (`st.navigation`): `app/main.py` is the entry point (page config, style, menu), the Run page moved to `app/run.py`, the History page is `app/history.py` | §10.2, §12 |
| 3 | Diff tab: one entry per round, picked from a list that starts at the latest round; the title says who changed what and after which verification result (`Round 1 · QA fix (after: lint failed)`), each changed file as a unified diff (`difflib`, `st.code(..., language="diff")`). The state keeps only the latest code and tests, so the rounds come from the checkpoint history (`Session.snapshots`, `get_state_history`); older runs get the tab too. Developer and QA edit different files, so the author follows from the file (`ui/diffs.py`) | §10.2, §18 |
| 4 | Prompts tab: one collapsible panel per logged call with the details, the full messages and the raw answer (`ui/prompts.py`); runs from before the log show a short note | §10.2 |
| 5 | History page: the runs of `RunStore.list_runs` (the same data as `devteam history`) as a table with a status filter; "Open" switches to the Run page with `?run=<run_id>` (`ui/history.py`). `run.json` now also stores `duration_s` (streaming time of the run, without the wait at a paused approval); older runs show the span between the first and last write of `run.json` | §10.2, §11 |

**v1.9 → v1.10 (Phase 5a, Streamlit main page)**

| # | Change | Section |
|---|---|---|
| 1 | `app/main.py` (`streamlit run app/main.py`): request field, "Require spec approval" toggle (off = `--yes`), live timeline with one `st.status` block per agent (input/output summary), spec approval screen (Approve / Revise with free text), verification panel (syntax, imports, lint, types, tests ✓/✗, test table with `contested`, truncated error output), result (code viewer, zip via `st.download_button`, tokens/time/models). The entry point is `app/main.py` instead of `app/streamlit_app.py`, so later pages can sit next to it | §10.2, §12 |
| 2 | The page logic without Streamlit lives in `devteam/ui/`: `flow.py` (start, pause at approval, answer, continue; synchronous, no thread) and `panels.py` (events + state → panel contents). The page only draws, so the logic is tested with fake agents and the page with `streamlit.testing.v1.AppTest` | §10.2, §10.3, §12 |
| 3 | `Session` additions, all optional (CLI unchanged): `start(..., run_id=...)` so the page knows the id before the stream starts and keeps it in `st.session_state` and in the URL (`?run=`); `on_update(node, values)` gives the raw node updates (spec, code, report) to the live timeline, because events only carry short messages and a step's checkpoint is not written yet when its update arrives; `pending_spec(run_id)` returns the approval payload of a waiting run, so a reloaded page draws the approval screen from the checkpoint | §10.1, §10.2 |
| 4 | `Session.resume` fix: when every task of a parallel step had written but the step was not committed yet (the stream stopped while their updates were arriving, which is exactly where a Streamlit rerun stops it), `get_state().next` is empty although the run is not finished. `resume` now treats a run as finished only if no tasks are pending either; streaming on applies the pending writes. Replayed steps' `__metadata__` entries are skipped | §10.2 |
| 5 | Streamlit pinned (`streamlit==1.67.0`, `>=1.67,<2`); `ruff` and a second `mypy --strict` hook cover `app/` | §14, §16 |
| 6 | Layout revision (still 5a): wide page with a summary strip (status badge, fix rounds, tokens, time, models per role), a live graph (`st.graphviz_chart`, DOT text, `rankdir=LR`) and two columns below it: the step feed (one collapsible block per event with a single state icon, collapsed, the last one open) and the workspace tabs Spec, Code, Tests, Verification, Result (approval at the top of the Spec tab). The graph's nodes and edges come from the compiled graph (`get_graph()`), not from a second list. Nodes write no start event, so `ui/graph_view.py` works out the running node from the last finished node with the graph's routers (`route_after_*`, `routing.evaluate`) and counts how often the loop edges were taken (`fix ×N`, `dispute ×N`, `revise ×N`). The tab list is defined once (`ui/layout.TABS`), so 5b adds Diff and Prompts there. Dark theme in `.streamlit/config.toml` | §10.2, §12 |

**v1.8 → v1.9 (review fixes after the Phase 0 and 3 merge, Phase 6a tasks, Phase 4 CLI)**

| # | Change | Section |
|---|---|---|
| 1 | Agent import checks follow the sandbox rule (`devteam/policy.py`): any standard library module that is not banned, plus `policy.allowed_imports`. Before, the Developer check only allowed the spec's `allowed_imports`, so code the sandbox accepts was sent back for repair, and a banned module listed by the Analyst passed the check but failed in the sandbox. The Analyst's `allowed_imports` is now checked against the same rule (a banned or non-stdlib module triggers its repair call). A test keeps the runner's banned list and `PolicySettings` in sync | §4.1, §4.2, §5.2, §9.8 |
| 2 | The sandbox image carries a `devteam.sandbox` label: a hash of `sandbox.Dockerfile` + `runner.py` (line endings normalized). `ensure_image` rejects an image built from other files ("out of date, rebuild"), so a changed runner can never run silently with an old image and the tag no longer has to be bumped by hand. The tag stays `devteam-sandbox:2` | §8.1 |
| 3 | Mutant scoring: a mutant stopped before any test runs (syntax, banned import, crash on import) is "invalid" and left out of the score instead of counting as caught; `bench.tasks check` reports it as a broken task; the tournament's `mutants_total` counts scorable mutants only | §9.5, §15.1 |
| 4 | `token_budget_per_run` 60K → 120K: the worst case with the configured `max_tokens` is ~102K (analyst ~4K, both writers ~10K each, 3 rounds × ~26K), and the reasoning models (DeepSeek, Nemotron) use most of their `max_tokens`. It is a runaway guard; real usage is printed by `python -m devteam.agents.smoke` | §9.6, §13 |
| 5 | Phase 6a started: the 6 tournament tasks in `benchmark/tasks` (001 top_words, 002 is_palindrome: easy; 003 roman_to_int, 004 merge_intervals: medium; 005 shortest_path, 006 min_meeting_rooms: hard), 3 mutants each. `bench.tasks check` passes; a second, independently written correct solution per task also passes every hidden test (the tests do not depend on details of the reference). Human review of the hidden tests is pending | §15.1, §16 |
| 6 | Phase 4 done: `python -m devteam run / resume / history / show / sandbox / models / bench` (`cli.py`, typer + rich); `session.py` drives a run with two callbacks (events, spec approval) and pauses/resumes from the SQLite checkpoint; `store.py` writes `run.json`, `events.jsonl`, the output folder (`solution.py`, both test files, `SPEC.md`, `report.json`) and a zip under `runs/<run_id>/`; `output.runs_dir` in `config.yaml`. LLM call logs (`runs/<run_id>/llm/`) are left for Phase 7 | §10.1, §11, §12 |

**v1.7 → v1.8 (Phase 3c, probe and tournament code)**

| # | Change | Section |
|---|---|---|
| 1 | `python -m devteam.llm.probe`: every configured model alone × the three agent schemas, with the real prompts; methods `json_schema` → `function_calling` → `json_mode`, first that passes 2 of 2 tries (schema + agent checks) wins; 429/5xx/timeouts leave the cell `UNAVAILABLE` instead of blaming the method; table + `runs/probe/<date>.csv`; the config is edited by hand | §9.5, §12 |
| 2 | Probe result in the config: DeepSeek `json_mode` (thinking mode rejects forced tool calls); Groq qwen out of QA (1000 output tokens/min); Nemotron out of the Analyst chain (no valid `Spec`), head of the QA chain with `max_tokens` 8000; `gpt-oss-120b` added as the last QA fallback (`json_mode`) | §9.4, §13 |
| 3 | `json_mode` gets the JSON schema of the expected output appended to the system message in the model layer (`SchemaInstructions`); the agent prompts do not change | §9.5, §9.7 |
| 4 | A Groq 429 "Request too large" (request above a per-minute limit) is not retried: the chain moves on at once | §9.6 |
| 5 | Benchmark task format fixed as the Phase 6a contract: `task.yaml` (request, difficulty, category, function_name, signature), `hidden_test.py`, `reference.py`, `mutants/*.py`; loader and `python -m devteam.bench.tasks check` | §12, §15.1, §16 |
| 6 | Runner tests-only mode (`TESTS_ONLY=1`): no lint/type stages, only `test_solution.py`; used for hidden tests and mutants so a score measures behavior. Sandbox image tag `devteam-sandbox:2` | §5.2, §8.1, §13 |
| 7 | Tournament code: `python -m devteam.bench.tournament`; `ModelFactory.pinned` pins a role to one model without fallback; family conflicts with the fixed partner are skipped; resumable CSV; per-model mean ± std over repetitions; QA scored on mutants after a reference check | §9.5 |
| 8 | The real tournament run and the model choice per role moved from Phase 3 to Phase 6a (they need the 6 benchmark tasks); Phase 3's exit criterion changed accordingly. §15.4 marked open: it still relies on Mistral | §9.5, §15.4, §16, §19 |
| 9 | The smoke command also prints the run time | §12 |
| 10 | After the five-task run: Developer `deepseek-flash` `max_tokens` 4000 → 8000 (it hit the length limit; DeepSeek has no tokens/min limit); Groq `gpt-oss-120b` added as the third Analyst model (`function_calling`, the only method that passed `Spec`) | §9.4, §13 |

**v1.6 → v1.7 (Phase 3b, agents and prompts)**

| # | Change | Section |
|---|---|---|
| 1 | Family rule per run: each role keeps a *set* of used families. A family is reserved before a call (parallel `developer_write` / `qa_write`), released if the call fails and kept if it succeeds; the partner check looks at used and reserved families. Before, a failed model's family blocked the partner, and a role that switched models freed the family it had used | §9.4 |
| 2 | The agents find the run's `RunContext` through a run scope that every agent node opens with the state's `run_id`; `llm/runs.py` keeps one context per run id and rebuilds it from the state's `usage` list (budget and Developer/QA families) when a resumed run is not in memory | §9.6, §12 |
| 3 | `BudgetExceeded`, `AllModelsFailed` and `AgentOutputError` (invalid output after the repair call) end the run as `aborted` instead of crashing the graph. Abort records go to a new `aborts` state field (with a reducer, since parallel branches can abort together); `verify` does nothing and routes to `finalize` when an abort is recorded, so no sandbox run follows an aborted branch. `finalize` returns the best verified attempt if there is one and emits an `error` event with a readable reason | §6, §7, §9.6, §9.8 |
| 4 | Repair call details: triggered by a parsing error, a Pydantic validation error, a code field that does not parse, or an agent check (Analyst: forced signature; Developer: `print`/`input`, imports outside `allowed_imports` (plus `typing`, `__future__`), the contract function at top level; QA: `from solution import <name>`, every edge case in `coverage_map` mapped to existing tests, every dispute answered in fix mode). The repair message holds the problems and the model's previous answer | §4.1–§4.3, §9.8 |
| 5 | Prompts are `prompts/*.md` with a system and a user part and `string.Template` variables, loaded as package data. The Developer's fix prompt always has the round summaries and the "do not repeat the same approach" rule, on every model | §4, §9.9, §12 |
| 6 | `python -m devteam.agents.smoke "<request>"` runs one request end to end with the real agents (no spec approval) as a temporary developer check until the Phase 4 CLI | §12 |

**v1.5 → v1.6 (Phase 3a, LLM layer)**

| # | Change | Section |
|---|---|---|
| 1 | Model ids updated from the providers' `/models` lists (28 Nov 2026): NVIDIA removed `moonshotai/kimi-k2.6` (410), the working NIM model is `nvidia/nemotron-3.5-lightning-30b-a3b`; DeepSeek's id is `deepseek-flash` (not `deepseek-v4-flash`); Groq lists `qwen/qwen3.8-27b` instead of `qwen/qwen3.6-27b` | §9.2, §9.4, §9.7, §13 |
| 2 | Mistral's free API tier was removed (402 `billing_no_api_budget_configured`); Mistral is now paid and optional, its config entries are commented out until the team decides | §9.2, §9.4, §13 |
| 3 | New starting assignment: Analyst Groq `gpt-oss-20b` → Gemini Flash-Lite → Nemotron; Developer DeepSeek `deepseek-flash` → Groq `gpt-oss-120b` → Nemotron; QA Groq `qwen3.8-27b` → Nemotron → Gemini Flash-Lite | §9.4, §13 |
| 4 | `ModelSpec` has a `family` field; the Developer/QA family rule is checked against it at call time | §9.4, §9.7, §13 |
| 5 | The fallback chain is walked by our own loop instead of LangChain's `with_fallbacks`, because the order (daily quota) and the family rule depend on the run so far. Models whose provider has no API key are left out with a warning; a model whose package is missing counts as a failed model | §9.6, §9.7 |
| 6 | A `retry-after` longer than `llm.max_retry_wait_s` (60 s) moves on to the next model at once instead of waiting; daily quota is counted per UTC day; the new `llm` config section holds the timeout, retry and quota settings | §9.6, §13 |
| 7 | `python -m devteam.llm.check` sends one short request per role through its chain (same path as the agents) and prints the model that answered and its real token usage | §12 |

**v1.4 → v1.5 (Phase 0, setup)**

| # | Change | Section |
|---|---|---|
| 1 | `settings.py` reads the API keys from `.env` with `pydantic-settings` (`ApiKeys`, `SecretStr`); an empty or missing key means "not set". Real environment variables win over `.env` | §11, §12 |
| 2 | `python -m devteam.llm.ping` sends one short request (`max_retries=0`) to every provider whose key is set (Groq `openai/gpt-oss-20b`, Mistral `codestral-latest`, NVIDIA NIM `nvidia/nemotron-3.5-lightning-30b-a3b`, Gemini `gemini-3.5-flash-lite`, DeepSeek `deepseek-flash`); providers without a key are skipped, a failing configured provider gives a non-zero exit code. This is the Phase 0 exit check, not the Phase 3 probe | §9.5, §12, §16 |
| 3 | `.pre-commit-config.yaml` uses local `language: system` hooks for `ruff` and `mypy`, so the versions match `requirements.txt`; tests (Docker) are not part of pre-commit | §12, §14 |
| 4 | The runner kills the tool's process group behind a `sys.platform` check, so `mypy --strict` passes on both Windows and Linux | §5.2 |

**v1.3 → v1.4 (Phase 1, sandbox)**

| # | Change | Section |
|---|---|---|
| 1 | The Dockerfile and `runner.py` live in the package (`src/devteam/execution/`), so the image can be built from an installed package: `python -m devteam.execution.sandbox build` | §8.1, §12 |
| 2 | Blocking lint rules narrowed to real errors only: `E9,F63,F7,F82` (unused imports etc. are style warnings) | §5.2 |
| 3 | Import rule: any standard library module except the banned list, plus `policy.allowed_imports`; relative imports and `__import__()` are rejected | §5.2 |
| 4 | pytest runs with `-s`, so output goes to the runner's size-capped pipe instead of pytest's in-memory capture (an endless `print` cannot exhaust memory) | §5.2 |
| 5 | A test killed by the memory/PID limit, or a missing/unreadable JUnit file, is reported with a clear reason instead of an empty error | §5.2 |
| 6 | The subprocess backend passes a minimal environment to the code, so API keys are never visible to it | §8.4 |

**v1.2 → v1.3**

| # | Change | Section |
|---|---|---|
| 1 | The whole document, all code, comments, log/event messages and tests are in English | all |
| 2 | Dependencies are installed with `pip install -r requirements.txt`; `requirements.txt` lists the Python version and every dependency. `uv`, `uv.lock` and `.python-version` were dropped | §12, §14, §16 |
| 3 | `Dispute` has a `test_file` field: a test with the same name can exist in both test files | §4.2 |
| 4 | Stagnation rule refined: code **and** tests unchanged, same failing tests, and no dispute before the last round (code staying the same while QA fixes the tests is not stagnation) | §5.3 |
| 5 | `ports.py` (agent/sandbox interfaces) and `testing/` (fakes, demo) added to the folder structure | §12 |

**v1.1 → v1.2 (design review)**

| # | Problem | Fix | Section |
|---|---|---|---|
| 1 | `/out` was a writable bind mount: the code under test could fake `report.json` or fill the host disk | `/out` mount **removed**. Code/test stages run in a child process started by the runner, their output goes to the runner's pipe; the report is written as a single JSON line to the runner's stdout | §5.2, §8 |
| 2 | Docker log size was unlimited (endless `print` → gigabytes of log files) | Child process output is truncated in the runner + `max-size` limit via `log_config` | §8.2, §8.3 |
| 3 | `ruff`/`mypy` tried to write caches on a read-only file system | `ruff --no-cache`, `mypy --cache-dir=/tmp/mypy` | §5.2 |
| 4 | `SqliteSaver.from_conn_string(...)` is a context manager and cannot be passed to `compile()` directly; it also did not work with the Streamlit thread | `SqliteSaver(sqlite3.connect(..., check_same_thread=False))` | §7 |
| 5 | When spec approval was skipped (`--yes`, benchmark), example tests were still treated as "user approved" | `examples_trusted` flag: without approval, example tests can be disputed too | §4.2, §5.1, §6 |
| 6 | Claude: `temperature` returns 400; forced `tool_choice` also returns 400 on Sonnet 5.5 | `temperature` is never sent to the Anthropic provider; the structured output method is chosen in config (`json_schema` first) | §9.3, §9.7 |
| 7 | LangChain's `InMemoryRateLimiter` only limits requests/second, not tokens/minute | We write our own token bucket; LangChain's limiter is only used for RPS | §9.6 |
| 8 | The "best attempt" was chosen by the raw number of passing tests; meaningless once the test set changes | Sort key: example tests → pass ratio → earlier attempt | §5.3 |
| 9 | Dispute loops had no arbiter (same test disputed/rejected forever) | If a second dispute on the same test is rejected, the test is marked `contested` and ignored by the router | §5.3 |
| 10 | 5 tasks × 1 run in the tournament could not measure a "≥10 point gap" (1 task = 20 points) | Tournament: 6 tasks × 3 repetitions; decision threshold based on means and spread | §9.5 |
| 11 | The benchmark was a single run and had no quota calculation | Every task runs 3 times, mean ± std; quota budget table | §15 |
| 12 | Banning `sys` blocked harmless uses (`sys.maxsize`) | `sys` removed from the banned list (Docker is the security boundary anyway) | §13 |
| 13 | Background thread + `interrupt` in Streamlit was fragile | The graph is streamed **synchronously** inside the Streamlit script; no thread | §10.2 |
| 14 | The schedule was per phase only, no division of work | Weekly targets + parallel two-person split | §16 |
| 15 | Folder name (`ai-dev-team`) did not match the repository name | `ai-software-dev` everywhere | §12 |

---

## 3. Architecture overview

### 3.1 Flow diagram

```mermaid
flowchart TD
    U([User request]) --> A[Analyst<br/>LLM]
    A --> R{Spec approval<br/>interrupt}
    R -- "revise (at most 2 times)" --> A
    R -- approve --> D[Developer: write<br/>LLM]
    R -- approve --> Q[QA: write tests<br/>LLM, does not see code]
    R -. automatic .-> E[Generate example tests<br/>deterministic]
    D --> V
    Q --> V
    E --> V
    V[Verification — Docker<br/>syntax → imports → ruff → mypy → pytest]
    V --> X{Router<br/>deterministic}
    X -- all passed --> F[Finalize]
    X -- "attempt ≥ 3 or stagnation" --> F
    X -- code error --> DF[Developer: fix<br/>LLM]
    X -- test error --> QF[QA: fix<br/>LLM]
    DF -- "no dispute" --> V
    DF -- "disputes a test" --> QF
    QF --> V
    F --> O([solution.py + tests + SPEC.md + report.json])
```

### 3.2 Core principles
1. **The LLM only does the creative work.** Routing, verification, running tests, generating example tests and checking limits are ordinary Python code.
2. **Independent verification.** Whoever writes the code and whoever writes the tests never see each other's output. Their only common ground is the specification.
3. **Everything is bounded.** Attempts, spec revisions, disputes, container time, memory, output/log size, token budget.
4. **Provider independence.** Changing a model only means changing the config.
5. **Observability.** Every step is recorded as an event. The UI and the CLI show the same event stream.

---

## 4. Agents

There are three LLM agents. All follow the same pattern: `(relevant slice of state) → prompt → structured output (Pydantic) → state update`. Prompts live in separate files under `prompts/` and are written in **English**, because models follow English instructions more consistently. Fields shown to the user (summary, assumptions) are produced in the user's language.

### 4.1 Analyst (Product Manager)

**Job:** Remove ambiguity from the request and turn it into a testable contract.

**Input:** The user request and, if any, the user's previous revision note. In benchmark mode also a mandatory `function_name` and `signature` (§15.1).

**Output schema (`Spec`):**
```python
class Param(BaseModel):
    name: str
    type: str                 # "str", "list[int]" ...
    description: str
    constraints: str | None   # "may be empty", ">= 0" ...

class Example(BaseModel):
    call: str                 # "top_words('a b a', 1)"
    expected: str | None      # "[('a', 2)]"  (Python literal)
    raises: str | None        # "ValueError"  (cannot be used together with expected)
    note: str | None

class EdgeCase(BaseModel):
    description: str
    expected_behavior: str

class Spec(BaseModel):
    title: str
    summary: str                     # in the user's language
    function_name: str               # snake_case, valid identifier
    signature: str                   # "def top_words(text: str, k: int = 5) -> list[tuple[str, int]]"
    docstring: str
    params: list[Param]
    returns: str
    edge_cases: list[EdgeCase]       # at least 3
    examples: list[Example]          # at least 3, at most 10
    assumptions: list[str]           # how ambiguities were resolved — shown to the user
    allowed_imports: list[str]       # v1: stdlib only
```

**Rules:**
- The module name is always `solution`. The Analyst cannot change it.
- Ambiguities are resolved by **making assumptions**, not by asking questions, and are written to `assumptions`. The user sees them on the approval screen and corrects them if needed.
- Validation in code: `signature` must parse with `ast.parse`, `function_name` must match the name in the signature, every parameter and the return value must be annotated, every example's `call` and `expected` must be valid Python expressions, `call` must call `function_name`, and `expected` and `raises` must not both be set. If validation fails, **one** repair call is made with the error message.

### 4.2 Developer (Senior Developer)

**Job:** Write clean, typed code that matches the spec and fix it when errors come back.

**Two modes:**

| Mode | Sees | Does not see |
|---|---|---|
| `write` (first draft) | Spec | Tests |
| `fix` | Spec, its own latest code, the truncated error report, the **source code** of the failing tests | Passing tests, earlier attempts (only short summaries) |

**Output schema:**
```python
class Dispute(BaseModel):
    test_file: Literal["test_solution.py", "test_examples.py"]
    test_name: str
    reason: str               # which part of the spec the test contradicts
    spec_quote: str           # verbatim quote from the spec (mandatory)

class CodeArtifact(BaseModel):
    code: str                 # full content of solution.py
    notes: str                # what changed, briefly
    disputes: list[Dispute] = []   # fix mode only
```

**Rules:** Type annotations are mandatory, `print` and `input` are forbidden, no side effects at module level (importing must run nothing), only standard library modules that are not banned may be used (the prompt asks for the ones in `allowed_imports`; the check follows the sandbox rule, §5.2). A dispute needs a concrete quote from the spec (`spec_quote`); the code checks that the quote really appears in the spec and rejects the dispute otherwise. The fix prompt includes the rule "do not break tests that currently pass".

**Disputing example tests:** If `examples_trusted = True` (the user **actually** approved the spec), tests in `test_examples.py` cannot be disputed. If approval was skipped (`--yes`, benchmark mode), `examples_trusted = False` and example tests can be disputed like any other test; such disputes are resolved by a deterministic **router rule**, not by QA (§5.3).

### 4.3 QA (Test Engineer)

**Job:** Write thorough pytest tests from the spec, without seeing the code.

**Two modes:**

| Mode | Sees |
|---|---|
| `write` | Spec only |
| `fix` | Spec, its own test file, the error report (only the part about its test file), the Developer's disputes if any |

**Output schema:**
```python
class DisputeResolution(BaseModel):
    test_name: str
    accepted: bool
    reason: str

class TestArtifact(BaseModel):
    code: str                                   # full content of test_solution.py
    coverage_map: dict[str, list[str]]          # edge case description -> test function names
    dispute_resolutions: list[DisputeResolution] = []   # fix mode
```

**Rules:** Imports with `from solution import <function_name>`. Writes at least one test per edge case in the spec (checked through `coverage_map`; one repair call if an edge case is missing). Tests must be deterministic and each must run in under 5 seconds. Uses `pytest.mark.parametrize` where useful. If it rejects a dispute it writes the reason and the test stays as is; if it accepts, it fixes the test.

### 4.4 Why 3 agents?
For single-file tasks, a separate "Architect" or "Reviewer" agent adds cost and latency with limited quality gains. Independent verification, deterministic checks and example tests already catch most of what a Reviewer would. The Reviewer agent is left as a **v2 option** (see §16) and its contribution can be measured with the benchmark.

---

## 5. Deterministic (non-LLM) nodes

### 5.1 Example test generator
Generates `test_examples.py` in code from the spec's `examples` list:

```python
# auto-generated - do not edit
import pytest
from solution import top_words

def test_example_1() -> None:
    assert top_words('a b a', 1) == [('a', 2)]

def test_example_3() -> None:
    with pytest.raises(ValueError):
        top_words('x', -1)
```

If the user approved the spec (`examples_trusted = True`), these tests are treated as "definitely correct" and the Developer cannot dispute them. If approval was skipped there is no such guarantee (the Analyst may have written a wrong `expected`); the dispute rules in §4.2 and §5.3 then apply.

### 5.2 Verification (one container run)
`runner.py`, running as PID 1 inside the container, executes the stages in order and **stops at the first blocking error**. Every stage that runs user code (ruff/mypy/pytest) runs in a **child process** started by the runner with `subprocess.run(..., capture_output=True, timeout=...)`. The child's stdout/stderr goes to the runner's pipe, not straight to the container log, and the runner truncates it. At the end the runner writes the report as **a single JSON line** to its own stdout (`@@REPORT@@ {...}`); the host reads that line. No writable host folder is mounted into the container.

| Stage | Tool | Blocking? | Target files |
|---|---|---|---|
| 1. Syntax | `ast.parse` | Yes | all files |
| 2. Import safety | AST scan (banned modules: `os`, `subprocess`, `socket`, `shutil`, `ctypes` …, anything outside `allowed_imports`) | Yes | `solution.py` |
| 3. Lint | `ruff check --no-cache --isolated --select E9,F63,F7,F82` | Yes (real errors only: syntax, invalid comparisons, undefined names) | all files |
| 3b. Style | `ruff check --no-cache --isolated --select E,W,F,B,UP,SIM` | No, reported only | `solution.py` |
| 4. Types | `mypy --strict --cache-dir=/tmp/mypy` | Yes | `solution.py` only |
| 5. Tests | `pytest -q --tb=short -s -p no:cacheprovider --timeout=5 --junitxml=/tmp/junit.xml` | Yes | test files |

**Tests-only mode** (`TESTS_ONLY=1`, `sandbox.verify(..., tests_only=True)`): stages 3 and 4 are skipped and only `test_solution.py` runs (`test_examples.py` may be empty). The benchmark uses it for hidden tests and mutants (§15.1), so a score measures behavior, not style or typing (a B0 baseline without type hints must not score 0 for that alone). Normal runs never use it.

> The AST import scan is not a security measure; it is an **early feedback** tool. The real security boundary is Docker (§8). We do not put security weight on a filter that is easy to bypass.

**Test results are read from JUnit XML, not from terminal output.** The JUnit XML is written under `/tmp` inside the container (a size-limited tmpfs), read by the runner and embedded in the report. Which test failed, in which file, with which kind of error (failure / error / collection error / timeout) is parsed reliably.

> **Known limitation (honesty note):** The code under test runs as the same user as the runner, so we do not guarantee 100% protection against code that *deliberately* tampers with the JUnit file or the runner's output. LLM-generated code does not do this on purpose; moreover the hidden tests, which are the headline metric (§15), run in a separate, clean container. **Host safety** (§1.3 item 3) is not affected: there is no writable host mount.

**Report schema:**
```python
class TestResult(BaseModel):
    file: str
    name: str
    outcome: Literal["passed", "failed", "error", "skipped"]
    message: str | None        # truncated, at most ~1500 characters

class VerifyReport(BaseModel):
    stage_failed: Literal["syntax", "imports", "lint", "types", "collection", "tests", "timeout"] | None
    failing_file: str | None
    diagnostics: str           # truncated raw output (at most ~4000 characters)
    tests: list[TestResult]
    passed: int
    failed: int
    duration_s: float
    style_warnings: list[str]
```

### 5.3 Router
A pure Python function that runs after the `verify` node. Rule table (the first matching rule, top to bottom, wins):

| Condition | Target |
|---|---|
| All stages passed (excluding `contested` tests) | `finalize` (success; any `contested` tests are listed separately in the report) |
| `attempt ≥ max_attempts` | `finalize` (failure, with the best attempt) |
| Stagnation: code **and** tests unchanged over the last two rounds, the same tests failing, and no dispute before the last round | `finalize` (failure, early stop) |
| syntax / lint / types error in `solution.py` | `developer_fix` |
| syntax / lint error in a test file | `qa_fix` |
| Collection error: `ImportError: cannot import name '<function_name>'` | `developer_fix` (contract violation) |
| Other collection errors in `test_solution.py` | `qa_fix` |
| Failing tests in `test_examples.py` | `developer_fix` (may dispute if `examples_trusted = False`) |
| Failing tests in `test_solution.py` | `developer_fix` (the Developer may dispute) |
| Timeout | `developer_fix`, with a "possible infinite loop / inefficient algorithm" hint |

After `developer_fix`: if there are valid `disputes`, go to `qa_fix`; otherwise go straight to `verify`.

**Dispute arbitration:**
- Dispute on a `test_solution.py` test → if QA accepts, it fixes the test; if it rejects, the test stays and `dispute_counts[test] += 1`.
- If the same test is disputed **a second time** and QA rejects again, the test is marked `contested`. `contested` tests do not count as failing for routing, but they are shown under a separate heading in the final report and the UI. This keeps the two agents from burning attempts on one test.
- Dispute on a `test_examples.py` test (only when `examples_trusted = False`) → it does not go to QA; the test becomes `contested` directly. Reason: QA did not write the example tests, so fixing them is not its job.

**Attempt counting:** The first draft does not count as an attempt. Every `developer_fix` run increments `attempt` by 1. `qa_fix` increments `attempt` by 1 when it comes straight from `verify` (test file error); when it comes after `developer_fix` (dispute round) it does not, because the round was already counted. The distinction is made by whether `disputes` is non-empty; `qa_fix` clears `disputes` on exit. `max_attempts = 3` (configurable).

**Best attempt:** After every `verify`, if the current attempt is better than the best so far by the sort key below, its code, tests and report are saved to `best`:

```python
def score(report, attempt):
    examples_ok = all(t.outcome == "passed" for t in report.tests if t.file == "test_examples.py")
    own = [t for t in report.tests if t.file == "test_solution.py" and not t.contested]
    ratio = sum(t.outcome == "passed" for t in own) / max(len(own), 1)
    return (examples_ok, ratio, -attempt)     # larger is better
```

A ratio is used instead of the raw number of passing tests because QA may change the test set during fix rounds. On a failed run the user gets this version, labeled "examples ✓/✗, N/M tests passed".

---

## 6. State design

```python
from typing import Annotated, Literal, TypedDict
import operator

class Event(TypedDict):
    ts: float
    node: str                  # "analyst", "verify" ...
    kind: Literal["start", "end", "info", "error"]
    message: str               # short text shown in the UI
    data: dict | None

class Usage(TypedDict):
    node: str
    model: str
    input_tokens: int
    output_tokens: int
    latency_s: float

class Snapshot(TypedDict):
    code: str
    tests: str
    example_tests: str
    report: dict
    score: tuple[bool, float, int]

class DevState(TypedDict, total=False):
    # input
    request: str
    run_id: str
    mode: Literal["interactive", "auto", "benchmark"]
    forced_signature: str | None
    # analysis
    spec: dict                     # Spec.model_dump()
    spec_feedback: str | None
    spec_revisions: int
    examples_trusted: bool         # True if the user really approved the spec
    # production
    code: str
    code_notes: str
    tests: str
    coverage_map: dict[str, list[str]]
    example_tests: str
    disputes: list[dict]
    dispute_counts: dict[str, int] # test key -> number of rejected disputes
    contested_tests: list[str]
    last_fix_disputed: bool
    # verification
    report: dict | None
    history: list[dict]            # per-round summary: attempt, stage_failed, failing tests, fingerprint, disputed
    attempt: int
    max_attempts: int
    best: Snapshot | None
    # result
    status: Literal["running", "passed", "failed", "aborted"]
    outcome_reason: str
    final: dict | None
    # fields written by parallel nodes → reducer needed
    events: Annotated[list[Event], operator.add]
    usage: Annotated[list[Usage], operator.add]
    aborts: Annotated[list[Abort], operator.add]   # {node, reason, message} of an aborted agent call
```

> `developer_write` and `qa_write` run in parallel in the same super-step. The fields both write (`events`, `usage`, and `aborts` when both abort) are merged with the `operator.add` reducer. Every other field is written by exactly one node (`code` by the Developer, `tests` by QA, `example_tests` by the example test generator).

---

## 7. Graph wiring (skeleton)

```python
import sqlite3
from langgraph.graph import StateGraph, START, END
from langgraph.types import interrupt, Command
from langgraph.checkpoint.sqlite import SqliteSaver

def spec_review(state: DevState) -> dict:
    if not config.require_spec_approval or state.get("mode") != "interactive":
        return {"spec_feedback": None, "examples_trusted": False}
    answer = interrupt({"spec": state["spec"]})      # the UI/CLI waits here
    if answer.get("approved"):
        return {"spec_feedback": None, "examples_trusted": True}
    if state.get("spec_revisions", 0) >= config.max_spec_revisions:
        # no revisions left: continue with the latest spec, tell the user via an event
        return {"spec_feedback": None, "examples_trusted": False}
    return {"spec_feedback": answer["feedback"],
            "spec_revisions": state.get("spec_revisions", 0) + 1}

def route_after_review(state: DevState):
    if state.get("spec_feedback"):
        return "analyst"
    return ["developer_write", "qa_write", "make_example_tests"]   # parallel fan-out

builder = StateGraph(DevState)
builder.add_node("analyst", analyst_node)
builder.add_node("spec_review", spec_review)
builder.add_node("developer_write", developer_write_node)
builder.add_node("qa_write", qa_write_node)
builder.add_node("make_example_tests", make_example_tests_node)
builder.add_node("verify", verify_node)
builder.add_node("developer_fix", developer_fix_node)
builder.add_node("qa_fix", qa_fix_node)
builder.add_node("finalize", finalize_node)

builder.add_edge(START, "analyst")
builder.add_conditional_edges("analyst",                  # aborted → finalize
    lambda s: "finalize" if s.get("aborts") else "spec_review", ["spec_review", "finalize"])
builder.add_conditional_edges("spec_review", route_after_review,
    ["analyst", "developer_write", "qa_write", "make_example_tests"])

# join: verify does not start until all three have finished; if one of them recorded
# an abort, verify does nothing and route_after_verify goes to finalize
builder.add_edge(["developer_write", "qa_write", "make_example_tests"], "verify")

builder.add_conditional_edges("verify", route_after_verify,
    ["finalize", "developer_fix", "qa_fix"])
builder.add_conditional_edges("developer_fix",
    lambda s: "finalize" if s.get("aborts") else "qa_fix" if s.get("disputes") else "verify",
    ["qa_fix", "verify", "finalize"])
builder.add_conditional_edges("qa_fix",
    lambda s: "finalize" if s.get("aborts") else "verify", ["verify", "finalize"])
builder.add_edge("finalize", END)

# Note: SqliteSaver.from_conn_string(...) is a context manager and cannot be passed
# to compile() directly. We open the connection ourselves. check_same_thread=False
# lets the CLI and Streamlit safely share the same checkpointer.
conn = sqlite3.connect("runs/checkpoints.sqlite", check_same_thread=False)
graph = builder.compile(checkpointer=SqliteSaver(conn))
```

**Important design detail: why separate `*_write` and `*_fix` nodes?**
`add_edge([...], "verify")` creates a *join*: `verify` does not fire until **all** listed nodes have finished. If only the Developer runs in a fix round, the join never completes and the flow hangs. That is why the first-draft nodes (attached to the join) are separate from the fix nodes (attached directly to `verify`). Both kinds call the same agent class; only the `mode` parameter differs.

**Second safety net:** `graph.stream(..., config={"recursion_limit": 30})`. Even if the router has a bug, the graph cannot loop forever.

**`interrupt` note:** When resumed after an `interrupt`, the `spec_review` node runs again from the top. Therefore nothing with side effects (LLM call, file write) happens before the `interrupt`.

**Running and resuming:**
```python
cfg = {"configurable": {"thread_id": run_id}, "recursion_limit": 30}
init = {"request": req, "mode": "interactive", "max_attempts": 3, "attempt": 0,
        "dispute_counts": {}, "contested_tests": []}
for update in graph.stream(init, cfg, stream_mode="updates"):
    render(update)                         # CLI or Streamlit
# after the interrupt:
for update in graph.stream(Command(resume={"approved": True}), cfg, stream_mode="updates"):
    render(update)
```

---

## 8. Sandbox: Docker on Windows

### 8.1 Image
`src/devteam/execution/sandbox.Dockerfile`:
```dockerfile
FROM python:3.12-slim
RUN pip install --no-cache-dir \
        "pytest==9.2.0" "pytest-timeout==2.4.0" "ruff==0.17.6" "mypy==2.4.1" \
 && useradd -u 1000 -m runner \
 && mkdir /work && chown root:root /work
COPY runner.py /opt/runner.py
USER runner
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/tmp
WORKDIR /work
ENTRYPOINT ["python", "/opt/runner.py"]
```
The image is built once (`python -m devteam.execution.sandbox build`; `devteam sandbox build` once the CLI exists). The image tag is `devteam-sandbox:2` since Phase 3c (the runner gained the tests-only mode of §5.2). Since v1.9 the image also carries a `devteam.sandbox` label with a hash of `sandbox.Dockerfile` and `runner.py`; the sandbox refuses an image whose label does not match the current files ("out of date, rebuild it"), so a changed runner can never run with an old image and the tag does not need to be bumped by hand any more. No packages are installed at run time; the network is off anyway. `HOME=/tmp` keeps tools from trying to write to the home directory on the read-only file system. Tool versions are pinned to the same versions as the development environment.

### 8.2 Run parameters

| Parameter | Value | Purpose |
|---|---|---|
| `network_mode` | `none` | No internet / local network access |
| `mem_limit` | `256m` (+ `memswap_limit=256m`) | Memory blow-up, no escape to swap |
| `nano_cpus` | `1e9` (1 CPU) | CPU usage |
| `pids_limit` | `64` | Fork bomb |
| `read_only` | `True` | Root file system is not writable |
| `tmpfs` | `/tmp: size=64m` | JUnit XML, mypy cache, temp files; size-limited |
| `user` | `1000:1000` | Not root |
| `cap_drop` | `["ALL"]` | No Linux capabilities |
| `security_opt` | `["no-new-privileges"]` | No privilege escalation |
| Mounts | Only `/work`, **read-only** (code + tests). **No** writable host mount | Code cannot change its own files, the report or the host; cannot fill the host disk |
| Total time | 60 s, `kill` if exceeded | Infinite loop |
| Per-test time | 5 s (`pytest-timeout`) | Keeps one slow test from eating the whole budget |
| Child process output | first ~64 KB kept by the runner | Endless `print` |
| `log_config` | `json-file`, `max-size=1m`, `max-file=1` | Keeps the Docker log file from filling the host disk (second safety net) |

### 8.3 Python side (skeleton)
```python
import json, tempfile
from pathlib import Path
import docker
from docker.types import LogConfig

REPORT_PREFIX = "@@REPORT@@ "

class DockerSandbox:
    def __init__(self, image: str = "devteam-sandbox:2"):
        self.client = docker.from_env()          # give a clear error if Docker Desktop is not running
        self.client.ping()
        self.image = image

    def verify(self, files: dict[str, str], function_name: str) -> VerifyReport:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp, "work")
            work.mkdir()
            for name, content in files.items():
                (work / name).write_text(content, encoding="utf-8")
            c = self.client.containers.run(
                self.image, detach=True, network_mode="none",
                mem_limit="256m", memswap_limit="256m",
                nano_cpus=1_000_000_000, pids_limit=64,
                read_only=True, tmpfs={"/tmp": "size=64m"}, user="1000:1000",
                cap_drop=["ALL"], security_opt=["no-new-privileges"],
                volumes={str(work): {"bind": "/work", "mode": "ro"}},
                working_dir="/work", environment={"FUNCTION_NAME": function_name},
                log_config=LogConfig(type="json-file", config={"max-size": "1m", "max-file": "1"}),
            )
            timed_out = False
            try:
                c.wait(timeout=60)
            except Exception:                    # requests ReadTimeout / ConnectionError
                c.kill()
                timed_out = True
            finally:
                logs = c.logs(stdout=True, stderr=False).decode(errors="replace")
                c.remove(force=True)
            return parse_report(logs, timed_out)

def parse_report(logs: str, timed_out: bool) -> VerifyReport:
    # the LAST report line written by the runner wins
    lines = [l for l in logs.splitlines() if l.startswith(REPORT_PREFIX)]
    if timed_out or not lines:
        return VerifyReport.timeout_or_crash(logs[-4000:], timed_out)
    return VerifyReport.model_validate(json.loads(lines[-1][len(REPORT_PREFIX):]))
```

### 8.4 Windows-specific notes
- Docker Desktop must run with the **WSL2 backend**. `C:\Users\...\AppData\Local\Temp` paths created by `tempfile` mount without problems (WSL2 file sharing is a bit slow; irrelevant for small files).
- Container start-up takes ~1–2 s on Windows. Acceptable. A "warm container pool" can be added in v2 if needed.
- Files must always be written with `encoding="utf-8"`; otherwise docstrings with non-ASCII characters break on Windows.
- On start-up the app checks Docker with `client.ping()` and prints "Start Docker Desktop" if it is not running.
- **Fallback mode:** `sandbox.backend: subprocess` is for development and tests only. It enforces timeouts but provides no isolation, and the UI shows a red warning.

### 8.5 Sandbox acceptance tests (Phase 1 exit criterion)
The following "bad" programs run in the sandbox and none of them may affect the host:
`while True: pass` · an `os.fork()` loop · `socket.create_connection(("8.8.8.8", 53))` · `open("/work/solution.py", "w")` · `shutil.rmtree("/")` · allocating 1 GB of memory · endless `print` · writing 1 GB to `/tmp` · `open("/out/report.json", "w")` (must fail because there is no such mount).

Expected result for each: the container stops within its limits, `VerifyReport` comes back with the right `stage_failed` (usually `timeout` or `tests`), no new file appears on the host, and the Docker log file stays under 1 MB.

---

## 9. LLM layer

### 9.1 Core decision: no lock-in to a single provider
Free API limits are tight and change often. The system is therefore **provider-agnostic**. Each role (Analyst, Developer, QA) has its own `provider:model` and fallback chain in the config. Which role uses which model is decided by measurement in the **Phase 3 model tournament** (§9.5), not by guessing.

This has a practical benefit: free limits apply **per provider and per model**. Spreading roles across providers lets each role spend its own quota instead of all of them choking on one. In addition, having the Developer and QA come from **different model families** lowers the chance that both share the same misunderstanding, which strengthens independent verification.

### 9.2 Free providers (as of November 2026 — verify in each console before starting)

| Provider | Card? | Limits (approx.) | Notable models | Data used for training? | Role in this project |
|---|---|---|---|---|---|
| ~~**Mistral** (Free mode)~~ | — | **Free API tier removed** (November 2026); requests return 402 until a paid budget is set up | Codestral (code), Mistral Medium/Large | — | Now paid and optional (decision pending); was planned as the main workload |
| **Groq** | No | 30 req/min, 1K req/day, **8K tokens/min** per model (1K/day and 8K/min confirmed from the `x-ratelimit-*` headers); `gpt-oss` 200K tokens/day | `openai/gpt-oss-120b`, `openai/gpt-oss-20b`, `qwen/qwen3.8-27b` | No | Fast, short calls (Analyst, QA). Tight tokens/min limit |
| **NVIDIA NIM** (build.nvidia.com) | No (phone verification) | ~40 req/min; credit-based on some accounts | `nvidia/nemotron-3.5-lightning-30b-a3b` (reliable). The catalog shrank: `moonshotai/kimi-k2.6` was removed (410); `kimi-k3.1-pro` and `glm-5.3-flash` are listed but did not answer within 2 minutes | Only development/testing use is allowed | Different model family (fallback for every role) |
| **Gemini** (AI Studio) | No | 3.8 Flash: **5 req/min, 20 req/day**; Flash-Lite: 15 req/min, 500 req/day | `gemini-3.5-flash-lite`, `gemini-3.8-flash` | **Yes** (outside the EU/UK; includes Turkey) | Last-resort fallback only. Daily limit is too low for this project |
| OpenRouter `:free` | No | 20 req/min, **50 req/day** (1,000/day after a $10 top-up) | Varies | Depends on the model | Not recommended (daily limit) |
| Cerebras | **Yes** | $5 trial credit, expires in 30 days | `gpt-oss-120b`, `qwen-3.8-27b` | No | No permanent free tier. Left out |

**Important notes:**
- Groq **removed** `llama-3.3-70b-versatile` and `llama-3.1-8b-instant` **in August 2026**. Do not use model names from old tutorials.
- Gemini's free tier shrank considerably in 2026: Pro models were removed entirely, and the newest Flash model's daily limit dropped to 20 requests. "1,500 requests/day" figures on the internet are outdated.
- Groq's 8K tokens/min limit applies to **input + output** combined. One Developer `fix` call (~4–5K input + 4K `max_tokens`) can fill it on its own. This was the reason Groq started as a Developer fallback; in the tournament (§9.5) a Developer call took ~2.2K tokens and fix rounds were rare, so `gpt-oss-120b` is now the Developer primary, with DeepSeek behind it for the daily 200K tokens.
- Check model ids against each provider's `/models` list before changing the config; catalogs change without notice (Kimi K2.6 on NIM, Qwen 3.6 on Groq).
- On the Gemini free tier (and on Mistral's former free tier) **your prompts may be used for model training**. Fine for a course project. If you use the system day to day with your own (private) code, turn the opt-out off on Mistral or use a paid provider for that work.

### 9.3 Paid options (only if the gap is really large)
Assume a single run uses roughly **~14K input + ~6K output tokens** (analysis ~2K, code ~3K, tests ~3K, each fix round ~4–5K).

| Provider / model | Price (per 1M tokens, input / output) | Est. per run | Benchmark (300 runs, §15) | Note |
|---|---|---|---|---|
| **DeepSeek V4 Flash** (API id `deepseek-flash`) | ~$0.14 / $0.28 (some sources quote $0.30 / $1.20 at peak hours for V4.1 Flash) | < 1 cent | ~$1–3 | Best price/performance. OpenAI-compatible API. A $5 top-up covers the whole project |
| DeepSeek V4 Pro | ~$1.74 / $3.48 (lower with promotions) | ~2–3 cents | ~$7–9 | For hard tasks |
| **Claude Sonnet 5.5** | $2 / $10 | ~9 cents | ~$27 | Highest-quality candidate. Mainly for the Developer role |
| Claude Haiku 5.5 | $0.10 / $0.50 (prompts under 100K tokens; $0.50 / $2.50 above) | < 1 cent | < $1 | Cheap Claude option for Analyst/QA |

**Recommendation:**
1. Development and daily use run **entirely on the free pool**.
2. If a paid model beats the free ones **clearly** on hidden tests in the tournament (§9.5) (mean gap ≥ 10 points **and** the two models' mean ± std ranges do not overlap), only the **Developer** role moves to that model. Analyst and QA can stay free.
3. If spreading the benchmark over several days of free quota becomes a problem, a $5 DeepSeek top-up is the cheapest way out.

**Claude (Anthropic) caveats:**
- **Sampling parameters:** Sonnet 5.5 and Haiku 5.5 return a **400 error** if `temperature`/`top_p`/`top_k` are set to non-default values. In addition, from API version `2026-10-21` on these parameters return 400 on **all** Claude models. Therefore every model of the `anthropic` provider is configured with `supports_temperature: false`, and the model factory never sends the parameter.
- **Forced tool calls:** On Sonnet 5.5, `tool_choice` `any` / `tool` (forcing a specific tool) returns 400. Some structured output methods work by forcing a tool, so the structured output method for Anthropic models is `json_schema` (§9.7, §13). The probe step (§9.5) verifies this as well.

### 9.4 Model assignment per role (tournament of 28 Nov 2026)

| Role | Primary | Fallback 1 | Fallback 2 | Rationale |
|---|---|---|---|---|
| Analyst | Groq `openai/gpt-oss-120b` (`function_calling`) | Gemini `gemini-3.5-flash-lite` (`json_schema`) | Groq `openai/gpt-oss-20b` (`json_mode`) | Not part of the tournament. Reordered after the probe of 6 Dec 2026: `gpt-oss-20b` no longer passes `Spec` with `json_schema` (v1.15). `gpt-oss-120b` uses `function_calling`, the method that passed `Spec` on 28 Nov and 10 Dec (v1.16) |
| Developer | Groq `openai/gpt-oss-120b` (`json_schema`, `max_tokens` 4000) | DeepSeek `deepseek-flash` (paid, small credit; `json_mode`, `max_tokens` 8000) | NIM Nemotron (`function_calling`, `max_tokens` 8000) | Tournament: `gpt-oss-120b` and `deepseek-flash` both 100% ± 0 on the hidden tests; the free model goes first (§9.3, §19). DeepSeek takes over when Groq's 200K tokens/day is used up (§9.6). Groq's 8K tokens/min was no problem (~2.2K tokens per call) |
| QA | Gemini Flash-Lite (`json_schema`) | Groq `openai/gpt-oss-120b` (`json_mode`) | NIM `nvidia/nemotron-3.5-lightning-30b-a3b` (`function_calling`, `max_tokens` 8000) | Tournament: Gemini caught the most mutants (91% ± 3) and is the fastest; a different family from the Developer primary |

*Starting assignment (before the tournament):* Developer DeepSeek → `gpt-oss-120b` → Nemotron, QA Nemotron → Gemini → `gpt-oss-120b`.

**Probe result (28 Nov 2026, §9.5; `runs/probe/2026-11-28*.csv`).** The method in brackets is the one the probe verified for that role. Changes against the first assignment:
- *DeepSeek `deepseek-flash`* runs in thinking mode, which rejects a forced tool call (400 "Thinking mode does not support this tool_choice"); LangChain maps `json_schema` to a tool call for DeepSeek, so both `json_schema` and `function_calling` fail. `json_mode` works for `CodeArtifact` and `TestArtifact`, with the schema added to the system message by the model layer (§9.5).
- *Groq `qwen/qwen3.8-27b`* is out of the QA chain: Groq limits it to **1000 output tokens per minute**, so any request with `max_tokens` above 1000 gets 429 "Request too large", and the QA answer needs ~4000. `openai/gpt-oss-120b` (`json_mode`; `json_schema` and `function_calling` failed on `coverage_map`) took its place as the last QA fallback.
- *NIM Nemotron* reasons at length: `TestArtifact` fits only with `max_tokens` 8000, and no method returns a valid `Spec` even with 8000 (length limit or no structured part), so it left the Analyst chain. It moved to the head of the QA chain.
- *Gemini Flash-Lite*: `json_schema` works for all three schemas except one `CodeArtifact` try that hit a 503 (high demand), where `json_mode` (an alias of `json_schema` in `langchain-google-genai`) then passed. It is not a Developer model.
- *Groq `openai/gpt-oss-20b`* only passes `Spec` (Analyst); its code/test answers broke the schema or the tool-call validation.
- *After the five end-to-end tasks:* `deepseek-flash` hit the length limit with `max_tokens` 4000 (its reasoning tokens count against it); DeepSeek has no tokens/min limit, so it now gets 8000. Groq `openai/gpt-oss-120b` became the third Analyst model, so the chain does not rest on Gemini's 500 requests/day; it passed `Spec` only with `function_calling`.

Mistral (Codestral, Medium) stays in the config as commented-out entries until the team decides whether to pay for it.

> To keep the Developer and QA from landing on the same model family at the same time, every `ModelSpec` has a `family`, and the factory skips, while walking the fallback chain, every family the other role has used **in that run** or has reserved for a call in flight (e.g. if the Developer fell back to Nemotron, QA does not use Nemotron in that run). A family is reserved before the call and only kept if the call succeeds, so a model that failed does not block the other role. The rule is only between Developer and QA.

### 9.5 Model tournament (probe in Phase 3, tournament run in Phase 6a)
Commands `python -m devteam.llm.probe` and `python -m devteam.bench.tournament` (`devteam models probe | tournament` once the Phase 4 CLI exists):

1. **Probe (capability test):** Every model in `config.yaml` (once, without the fallback chain; rate limits and daily quota apply) is asked for the three agent schemas, `Spec`, `CodeArtifact` and `TestArtifact` (its `coverage_map` is a dict, which strict JSON schema modes may reject), with the agents' **real prompts** on a fixed small task (Fibonacci). Methods are tried in the order `json_schema` → `function_calling` → `json_mode`; the first one that works ends the search for that schema. *Works* means: no parsing error, Pydantic validation passes **and** the agent's own checks pass (the same `validate_answer` the agents use), on **both** of 2 tries. A 429/5xx/timeout that outlasts the retries says nothing about the method: that cell is reported as `UNAVAILABLE` and probed again later. Output: a model × schema table (method, latency, tokens, errors) and `runs/probe/<date>.csv` (one row per try). The config is not written by the tool (its comments would be lost); the working method is copied into `structured_method` by hand, per role entry. For `json_mode` the provider only guarantees *some* JSON object, so the model layer adds the JSON schema of the expected output to the system message (`SchemaInstructions` in `factory.py`); the agent prompts stay as they are.
2. **Tournament:** **6 tasks** from the benchmark (2 easy, 2 medium, 2 hard); each candidate model runs **3 times** per task **in the Developer role** (other roles fixed), i.e. 18 runs per model. Measured: success on hidden tests (mean ± std over the repetitions), number of fix rounds, time, tokens. *Fixed* means pinned: `ModelFactory.pinned` replaces a role's chain with one model and no fallback, so a failing model aborts the run instead of hiding behind a fallback. By default the other roles are pinned to the first model with a key in their chain (`--fixed ROLE=KEY` to choose). A candidate of the same family as the fixed partner (Developer ↔ QA, §9.4) is reported and skipped. Runs are in benchmark mode: the task's signature is forced, no spec approval.
3. The same is done for the QA role. For QA, the metric is the rate at which it catches **deliberately buggy reference solutions** (mutation testing). 3 mutants are prepared by hand per task (e.g. an off-by-one boundary, wrong ordering, a missing exception). QA's final `test_solution.py` first runs against `reference.py`; if it fails there the tests are wrong, the run gets no mutant score (counted as 0 in the summary) and is listed under "ref fails". Otherwise each mutant runs in its own clean container; a mutant is caught when at least one test fails or times out. A mutant stopped before any test runs (syntax error, banned import, crash on import) is invalid: it is left out of the score, and `bench.tasks check` reports it.
4. Results go to `benchmark/results/tournament.csv`, one row per (role, model, task, repetition), written as soon as the run is scored. Calling the same command again skips the rows already in the file, so the tournament can be spread over several days of free quota; a run that ends in `all_models_failed` (quota gone, model down) is not written and stops the tournament. At the end a per-model summary is printed. The winners go into `config.yaml`. This table is the answer to "why did we choose this model?" in the report.

> **Moved to Phase 6a (decision of 28 Nov 2026):** Phase 3c built and tested the tournament code on a small fixture task; the real tournament run and the model choice per role need the 6 benchmark tasks and happen in Phase 6a.

**Failed runs.** A run that the candidate itself ends with an error that waiting does not fix (a 400 such as "Failed to generate JSON", the length limit, invalid output after the repair call) is written as `aborted` and scored like any other run: hidden score 0 for a Developer without code, no mutant score (counted as 0) for a QA run without tests. Trying such a run again until it works would hide how often the model fails. Only an `all_models_failed` caused by 429/5xx/timeouts stops the tournament. A run ended by a pinned partner (no answer or invalid output) says nothing about the candidate; it is tried again, and after 3 tries the tournament stops.

**Result (28 Nov 2026, `benchmark/results/tournament.csv`).** 6 tasks × 3 repetitions per candidate, 108 runs, ~716K tokens, ~0.7 h of run time. Analyst pinned to Gemini Flash-Lite in both tournaments (`gpt-oss-20b` failed about half of its Spec calls with a 400, and a pinned role has no fallback). Developer tournament: QA pinned to Gemini (with Nemotron as QA, the family rule would have skipped the Nemotron Developer). QA tournament: Developer pinned to `deepseek-flash`. "Hidden pass" is the share of tasks whose final code passes every hidden test (mean ± std over the 3 repetitions).

| Role | Model | Runs | Aborted | Hidden pass | Fix rounds | Time / run | Tokens / run | Mutants caught | Ref fails |
|---|---|---|---|---|---|---|---|---|---|
| Developer | Groq `gpt-oss-120b` | 18 | 0 | 100% ± 0 | 0.1 | 14 s | 5,208 | — | — |
| Developer | DeepSeek `deepseek-flash` | 18 | 0 | 100% ± 0 | 0.0 | 11 s | 5,816 | — | — |
| Developer | NIM Nemotron | 18 | 11 | 39% ± 10 | 0.0 | 32 s | 4,689 | — | — |
| QA | Gemini Flash-Lite | 18 | 0 | 100% ± 0 | 0.1 | 16 s | 6,407 | 91% ± 3 | 0 |
| QA | Groq `gpt-oss-120b` | 18 | 0 | 94% ± 10 | 0.1 | 18 s | 8,077 | 85% ± 3 | 0 |
| QA | NIM Nemotron | 18 | 9 | 100% ± 0 | 0.1 | 53 s | 9,590 | 44% ± 15 | 0 |

- Every Nemotron failure is the length limit (`max_tokens` 4000 as Developer, 8000 as QA): it reasons until the answer no longer fits. It stays last in both chains.
- The two Developer leaders cannot be told apart on these 6 tasks: no hidden test failed in their 36 runs, and only 5 of the 108 runs needed a fix round. The remaining 14 tasks may separate them.
- The mutant scores are not at the ceiling: one mutant of 004 was missed in every finished run, one of 002 in most. QA's hidden pass also depends on its tests (one `gpt-oss-120b` QA run led to a fix that fails a hidden test of 006).
- Two Developer runs in which the pinned Analyst (Gemini) returned an invalid `Spec` for 005 were removed from the file and run again under the rule above. One `gpt-oss-120b` Developer run that failed with a 400 before the rule existed was run again and passed, so that failure is not in the table.

> **Why 6 × 3?** With 5 tasks × 1 run, a single task is worth 20 points; a "10 point gap" is the noise of half a task. With 18 runs, one run is worth ~5.5 points and the repetitions make the spread measurable. With 4–5 candidates the total is ~90 runs, which fits into 1–2 days of free quota (the real run: 108 runs in one day).

### 9.6 Rate limits and quota management
- **Client-side limiter (written by us):** For every `provider:model`, two token buckets: requests per minute and tokens per minute (from the config). Before a request, the estimated tokens (`input + max_tokens`) are taken from the bucket and corrected with the real usage when the response arrives. If the quota would run out, the request waits. LangChain's `InMemoryRateLimiter` only limits requests per second, so it is not enough on its own; it can only serve as the RPS layer.
- **429 handling:** Exponential backoff honoring the `retry-after` header (`tenacity`), at most 3 tries; 5xx, timeouts and connection errors are retried the same way. Then move to the next model in the fallback chain. Other errors (400, 401, 404, a missing provider package) move on at once, and so does a `retry-after` longer than `llm.max_retry_wait_s` (e.g. a used-up daily quota) and a 429 "Request too large" (a single request above a per-minute limit, such as Groq's output tokens per minute; waiting never makes it fit). The SDKs' own automatic retries are disabled with `max_retries=0` so the two retry layers do not multiply.
- **Daily quota tracking:** Each provider/model's daily requests and tokens are counted in `runs/quota.sqlite` (per UTC day). A model past `llm.daily_limit_margin` (90%) of its `rpd`/`tpd` is automatically moved to the end of the chain for that day.
- **Run budget:** Every call's real tokens are added to the run's counter. If `token_budget_per_run` is exceeded, `BudgetExceeded` is raised and the run becomes `aborted`: the agent node catches it, records the abort, and the graph goes to `finalize` without another sandbox run. The context of a run (budget + families) is found by its `run_id` and rebuilt from the state's `usage` list after a restart (`llm/runs.py`).

### 9.7 Model factory
LangChain has ready-made integrations for Mistral, Groq, Gemini, Anthropic and DeepSeek. NVIDIA NIM is OpenAI-compatible, so it connects via `init_chat_model(..., model_provider="openai", base_url=...)`. Implemented in `src/devteam/llm/factory.py`:

```python
def build(spec: ModelSpec, api_key: SecretStr, *, fix_mode: bool = False, ...) -> ChatModel:
    kwargs = {"api_key": ..., "max_tokens": spec.max_tokens, "max_retries": 0,  # we retry (§9.6)
              "timeout": settings.llm.request_timeout_s}
    temperature = temperature_for(spec, fix_mode=fix_mode)   # always None for anthropic
    if temperature is not None:
        kwargs["temperature"] = temperature
    if spec.provider == "nvidia":                             # OpenAI-compatible endpoint
        return init_chat_model(spec.model, model_provider="openai",
                               base_url="https://integrate.api.nvidia.com/v1", **kwargs)
    return init_chat_model(f"{spec.provider}:{spec.model}", **kwargs)
    # e.g. "groq:openai/gpt-oss-20b", "deepseek:deepseek-flash",
    #      "google_genai:gemini-3.5-flash-lite", "anthropic:claude-sonnet-5-5"

factory = ModelFactory.from_settings(settings, keys)        # limiter + daily quota
run = RunContext(settings.workflow.token_budget_per_run)    # one per run: budget + families
chain = factory.structured("developer", CodeArtifact, run, fix_mode=True)
result = chain.invoke(messages)   # ChainResult(value={"raw", "parsed", "parsing_error"}, spec, usage)
```

`ModelChain.invoke` walks the role's chain at call time: models without an API key are already left out; the order comes from the daily quota (§9.6); a model of the partner role's family is skipped (§9.4); each model is wrapped with **its own** structured-output method (`structured_method`, anthropic: `json_schema`; for `json_mode` the JSON schema is appended to the system message, because that mode only asks for *some* JSON object); every try passes the token buckets and the `tenacity` retry; the real usage goes to the rate limiter, the daily quota and the run's counter. With `include_raw=True` parsing errors do not raise; they come back in the `parsing_error` field. So **network/quota errors** trigger a switch along the fallback chain, while **schema errors** trigger the single repair call of §9.8. If every model fails, `AllModelsFailed` lists each model's reason.

### 9.8 Structured output reliability
- First `with_structured_output` is tried with the model's `structured_method` from the config.
- On a Pydantic validation error, **one** repair request is made with the error message and the model's previous answer. If that fails too, the model is dropped and the next model of the role's chain starts again from the original messages (it does not see the rejected answers), again with at most one repair (v1.17). Only when no model is left is `AgentOutputError` raised; the node emits an `error` event and the run becomes `aborted`. There is no repair loop on one model: the chain length bounds the calls, and the token budget (§9.6) still applies. The family of a dropped model is released for the partner role unless an earlier call of the run used it (§9.4).
- Agent checks in code trigger the same repair: the Analyst's forced signature, the Analyst's `allowed_imports` (no banned or non-stdlib module), the Developer's banned names (`print`, `input`) and imports the sandbox would reject (the same rule as the runner, `devteam/policy.py`: any non-banned standard library module plus `policy.allowed_imports`), QA's `from solution import <function_name>`, its `coverage_map` (every edge case, existing test names) and its answers to every dispute.
- Extra check for code fields: if `ast.parse(code)` fails, that also triggers a repair (not counted as an attempt, but counted by the token counter).
- Models that do not support structured output are already eliminated in the probe step (§9.5).

### 9.9 Temperature settings
On models that support it: Analyst 0.2, Developer 0.2 (0.4 in fix mode, so it does not repeat the same mistake), QA 0.3. On models that do not (all Claude models) the parameter is never sent; in fix mode, variety comes from including a short summary of the previous attempt in the prompt together with a "do not repeat the same approach" instruction.

---

## 10. Interfaces

### 10.1 CLI (daily use)
With `typer` + `rich` (implemented in Phase 4: `src/devteam/cli.py`, run as `python -m devteam ...`; the `devteam` launcher works too, but Windows Smart App Control may block it):
```
devteam run "Write a function that finds the 5 most frequent words in a text"
devteam run "..." --yes            # skip spec approval (examples_trusted = False)
devteam run "..." --out ./output --max-attempts 5 --show-code
devteam resume <run_id>            # continue a run paused at spec approval or interrupted
devteam history                    # past runs (runs/<run_id>/run.json)
devteam show <run_id> [--code] [--events]
devteam sandbox build | check      # build the image / check Docker and the image
devteam models ping | check | probe
devteam bench tasks check | tournament ...   # §9.5, §15
```
Live view: one line per event with ✓ (done), ✗ (failed or a verification round with failing tests) or · (info), under a spinner; at the end a summary (status, reason, result label, attempts, models per role, tokens, time, output folder and zip). Spec approval shows the signature, parameters, edge cases, examples and assumptions and asks: approve / revise (free text) / quit. Quit and Ctrl+C both keep the run: `resume` continues it from the SQLite checkpoint, in a new process if needed; a run id prefix is enough. The graph is driven by `session.py`, which only needs two callbacks (an event sink and the spec question), so the Streamlit app (§10.2) reuses it unchanged.

### 10.2 Streamlit (demo)
- **Input field** and a "Require spec approval" toggle.
- **Live timeline:** one `st.status` block per agent, with input/output summaries inside and the full prompt/response in expandable panels.
- **Spec approval screen:** function signature, examples table, edge cases, assumptions. "Approve" or "Revise" (free text) buttons. Works with `interrupt` + `Command(resume=...)`; the `thread_id` is kept in `st.session_state`.
- **Verification panel:** stage by stage (syntax ✓, lint ✓, types ✗ …), a test table (passed/failed/`contested`), truncated error output.
- **Attempt history:** for every round, a diff of the relevant file against its previous version (`difflib.HtmlDiff` or `st.code(..., language="diff")`). The most effective way to show in the demo that the system "fixes itself".
- **Result:** code viewer, zip via `st.download_button`, token/time/model usage summary.
- **History page:** previous runs (a separate page via `st.navigation`).

**Execution model (v1.2 decision): no thread, synchronous streaming.** The graph runs directly inside the Streamlit script in a `for update in graph.stream(...)` loop, and every update is written to the matching `st.status` / `st.empty()` placeholder. Rationale:
- Streamlit reruns the script from the top on every interaction. A background thread + queue setup constantly fights this model (threads cannot write to the UI, polling with `st.fragment(run_every=...)` is needed, half-finished threads pile up).
- The flow naturally splits into two parts: up to the `interrupt` (Analyst) and from `resume` to the end (production + verification). The only moment the user clicks is the `interrupt`, and by then the stream has already ended. When "Approve" is clicked the script reruns, `Command(resume=...)` is sent with the `thread_id`, and the second stream starts.
- Refreshing the page does not lose state, because everything is in the SQLite checkpointer (§7). On reload the last state is drawn with `graph.get_state(cfg)`.

**Implementation (Phase 5a):** `app/main.py` drives the run through `devteam.session.Session` (the same as the CLI) with `ask_spec` returning `None`, so the run pauses at the interrupt; the run id is kept in `st.session_state` and in the URL (`?run=<run_id>`, so a reload of the browser tab finds it). Approve / Revise call `Session.resume` with that one answer; if a revision leads to a new spec, the run pauses again for the next click. After every stream the script reruns and draws the run from the checkpoint (`Session.state`, `Session.pending_spec`). Any click while a run streams makes Streamlit stop the script, and with it the stream; the checkpoint keeps the finished steps and the page shows a Continue button (`Session.resume`). The page logic is in `devteam/ui/` without Streamlit. Layout: summary strip, then the live graph (node colors by state; the running node is derived from the last finished node and the state with the graph's routers, since nodes only report when they finish; loop edges carry `fix ×N` counters), then the step feed on the left and the workspace tabs (Spec with the approval, Code, Tests, Verification, Result) on the right. 

**Implementation (Phase 5b):** the app has a page menu (`st.navigation`): `app/main.py` is the entry point, `app/run.py` the Run page, `app/history.py` the History page. Two more workspace tabs: **Diff** shows each round's changes to `solution.py` and the tests against their previous version, with a round selector and titles such as `Round 1 · Developer fix (after: 2 tests failed)`; the rounds are read from the checkpoint history (`Session.snapshots`), since the state keeps only the latest files. **Prompts** shows every LLM call of the run from the call log in `runs/<run_id>/llm/` (§11): model, method, tokens, time, fallbacks, the full messages and the raw answer. The **History** page lists `runs/` like `devteam history`, filters by status and opens a run on the Run page (`?run=<run_id>`). The logic of all three is in `devteam/ui/` (`diffs.py`, `prompts.py`, `history.py`).

**UI revision (8 Dec 2026):** a light main theme; every color, type size, spacing and icon is a token in `ui/theme.py`, which also generates `.streamlit/config.toml` (one state has one color and one icon on every part of the page; a dark palette is kept as an alternative). Before the first run a welcome card shows the logo, the three agents and example requests that fill the request box. The summary card holds one card per agent (avatar, state, model; `ui/team.py`, read from the same node states as the graph, so the two cannot disagree) and a progress row Spec → Approval → Code + tests → Verify → Result. Each step of the feed shows the agent's avatar, or the logo for steps that are not an agent (`ui/avatars.py`). Empty tabs say what will appear there, and aborted runs get a hint. The Result tab has a "Download report" button: one Markdown file (`report-<run_id>.md`) built from the stored run through the same functions as the tabs, without a model call (`ui/report.py`).

### 10.3 Why Streamlit? (alternatives considered)

| Option | Pros | Cons | Decision |
|---|---|---|---|
| **Streamlit** | Pure Python, the team already knows it, `st.status`/`st.code`/`st.download_button` cover almost everything out of the box, a demo is ready in a week | Rerun model; weak for long-running work and real-time push | **Chosen** (the synchronous model in §10.2 neutralizes its weak spot) |
| Chainlit | Shows LangGraph steps as a ready-made "step" tree, ready-made approval message for `interrupt` | Locked into a chat UI; custom panels such as the test table, diff panel and stage indicator are hard | Would be chosen for a chat product |
| Gradio | Fast, `gr.Code`, shareable link | Multi-panel, stateful screens (approve → continue) are more work than in Streamlit | Not needed |
| NiceGUI | Real async + websockets; live updates feel natural | Less known, weaker docs, learning cost for the team | In v2 if "productization" is needed |
| FastAPI + React/Next.js | Most flexible, most professional look | Two languages, two projects; the UI alone would take 1.5–2 of the 4 weeks | Too much for 4 weeks |

**Summary:** For a 4-week project aimed at a demo and a report, Streamlit is the lowest-risk choice. The UI's only job is to show graph events; all logic stays in `src/devteam`, so switching to another interface later only means changing the `app/` folder.

---

## 11. Persistence and logging

| What | Where | Purpose |
|---|---|---|
| Graph checkpoints | `runs/checkpoints.sqlite` (LangGraph `SqliteSaver`) | Resume after `interrupt`, history, debugging |
| Run record | `runs/<run_id>/run.json` (request, mode, status, label, attempts, tokens, models, timestamps) | `devteam history` / `show` |
| Event stream | `runs/<run_id>/events.jsonl` | Replaying the UI, report |
| Outputs | `runs/<run_id>/output/` (`solution.py`, `test_solution.py`, `test_examples.py`, `SPEC.md`, `report.json`) + `runs/<run_id>/<run_id>.zip` | Download |
| LLM calls | `runs/<run_id>/llm/<seq>-<node>.json` (messages, raw answer, parsed output or error, model, method, fallbacks, tokens, time; `llm/calllog.py`) | Prompts tab, `devteam show --llm`, prompt improvement |
| Quota counter | `runs/quota.sqlite` | Daily limit tracking (§9.6) |
| LangSmith | optional, if `LANGSMITH_API_KEY` is set | Visual tracing |

Secrets (`MISTRAL_API_KEY`, `GROQ_API_KEY`, `NVIDIA_API_KEY`, `GOOGLE_API_KEY`, `DEEPSEEK_API_KEY`, `ANTHROPIC_API_KEY` etc.) live only in the `.env` file, which is in `.gitignore` and never written to logs. Request headers are not recorded when LLM calls are logged, and every API key value (or anything shaped like a provider key) in a record is replaced with `***` before it is written.

---

## 12. Folder structure

```
ai-software-dev/
├── pyproject.toml                 # package metadata + ruff / mypy / pytest settings
├── requirements.txt               # Python version note + every dependency (pip install -r)
├── .env.example
├── config.yaml
├── README.md
├── LICENSE
├── .pre-commit-config.yaml
├── .github/workflows/ci.yml       # CI: ruff, mypy, sandbox image, pytest with the Docker tests
├── tools/                         # venv_run.py (pre-commit), bench_report.py, bench_rerun.py
├── docs/
│   └── ai-software-dev.md         # this document
├── src/devteam/
│   ├── __init__.py
│   ├── settings.py                # config.yaml + .env → Pydantic Settings
│   ├── state.py                   # DevState, Event, Usage, Snapshot
│   ├── schemas.py                 # Spec, CodeArtifact, TestArtifact, VerifyReport ...
│   ├── graph.py                   # node registration, edges, compile
│   ├── ports.py                   # agent/sandbox interfaces (Protocol) + fix contexts
│   ├── routing.py                 # route_after_verify, dispute arbitration, stagnation, best score (pure functions)
│   ├── events.py                  # event creation
│   ├── llm/
│   │   ├── ping.py                # Phase 0: one test request per configured provider
│   │   ├── check.py               # Phase 3a: one request per role through its chain, real tokens
│   │   ├── probe.py               # Phase 3c: structured output method per model × schema (§9.5)
│   │   ├── factory.py             # build, structured, fallback chain, retries, family rule, pins
│   │   ├── rate_limit.py          # per-model request + token buckets
│   │   ├── quota.py               # daily quota tracking (SQLite)
│   │   ├── usage.py               # token counter, budget check
│   │   ├── calllog.py             # every agent call → runs/<run_id>/llm/, keys masked (§11)
│   │   └── runs.py                # run id → RunContext (budget + families), rebuilt from state
│   ├── agents/
│   │   ├── base.py                # shared: load prompt → call → validate → repair
│   │   ├── analyst.py
│   │   ├── developer.py
│   │   ├── qa.py
│   │   ├── wiring.py              # settings → ModelFactory → three agents + sandbox (Deps)
│   │   └── smoke.py               # temporary: one request end to end (until the Phase 4 CLI)
│   ├── prompts/
│   │   ├── analyst.md
│   │   ├── developer_write.md
│   │   ├── developer_fix.md
│   │   ├── qa_write.md
│   │   └── qa_fix.md
│   ├── execution/
│   │   ├── sandbox.py             # DockerSandbox, SubprocessSandbox (fallback), image build/check
│   │   ├── sandbox.Dockerfile     # sandbox image
│   │   ├── runner.py              # in the container: syntax → imports → ruff → mypy → pytest; report to stdout
│   │   ├── example_tests.py       # Spec.examples → test_examples.py
│   │   ├── test_sources.py        # source code of failing tests for the Developer
│   │   ├── demo.py                # §8.5 bad programs, `devteam sandbox demo`
│   │   └── report.py              # runner JSON → VerifyReport, truncation
│   ├── nodes/                     # graph nodes: connect agents + execution to the state
│   │   ├── analysis.py
│   │   ├── production.py
│   │   ├── verification.py
│   │   └── finalize.py
│   ├── bench/                     # Phase 3c: benchmark tasks and the model tournament
│   │   ├── tasks.py               # task format (§15.1), loader, `check` (reference + mutants)
│   │   ├── scoring.py             # hidden tests and mutants in a clean container (tests-only)
│   │   └── tournament.py          # one role, candidate models, other roles pinned (§9.5)
│   ├── testing/                   # fake agents + fake sandbox (Phase 2), demo
│   │   ├── fakes.py
│   │   └── demo.py
│   ├── session.py                 # drives a run for any interface: events, spec approval, pause/resume
│   ├── store.py                   # runs/<run_id>/: run.json, events.jsonl, llm/, output/ + zip
│   ├── ui/                        # page logic without Streamlit (Phase 5)
│   │   ├── flow.py                # start, pause at spec approval, answer, continue
│   │   ├── graph_view.py          # node states, loop counters, DOT text of the live graph
│   │   ├── layout.py              # summary strip, step feed, workspace tabs
│   │   ├── panels.py              # events + state → agent details, verification, result
│   │   ├── diffs.py               # Diff tab: rounds from the checkpoint history
│   │   ├── prompts.py             # Prompts tab: LLM call log → panels
│   │   ├── history.py             # History page: run.json files → table rows
│   │   ├── theme.py               # design tokens; generates .streamlit/config.toml
│   │   ├── team.py                # agent cards: avatar, state, model
│   │   ├── avatars.py             # round pictures next to the steps of the feed
│   │   └── report.py              # Markdown report of a finished run (Result tab)
│   ├── policy.py                  # import rule for generated code (shared with the runner)
│   ├── cli.py                     # `python -m devteam ...` (typer + rich)
│   └── __main__.py
├── app/
│   ├── main.py                    # Streamlit entry point (§10.2): page menu
│   ├── run.py                     # Run page: only draws, logic in devteam/ui
│   ├── history.py                 # History page
│   └── assets/                    # agent avatars and logos
├── benchmark/
│   ├── tasks/                     # format in §15.1 (Phase 6a writes the tasks)
│   │   ├── 001_top_words/
│   │   │   ├── task.yaml          # request, difficulty, category, function_name, signature
│   │   │   ├── hidden_test.py     # hidden tests written by humans
│   │   │   ├── reference.py       # hand-written correct solution
│   │   │   └── mutants/           # deliberately buggy solutions for the QA tournament (§9.5)
│   │   └── ...
│   ├── run_bench.py
│   └── results/                   # tournament.csv (§9.5), benchmark CSVs (§15.5); rerun/ (§15.7)
├── tests/                         # the system's OWN tests
│   ├── test_schemas.py
│   ├── test_routing.py            # every routing branch + dispute arbitration + best score
│   ├── test_example_tests.py
│   ├── test_report_parsing.py
│   ├── test_runner.py             # runner stages with the real tools, via the subprocess backend
│   ├── test_rate_limit.py
│   ├── test_quota.py, test_usage.py, test_llm_factory.py, test_llm_check.py
│   ├── test_agents.py, test_run_context.py, test_graph_abort.py   # agents on fake models, family rule, aborts
│   ├── test_probe.py, test_factory_pins.py, test_bench.py          # probe, role pins, tasks + tournament
│   ├── fixtures/bench_tasks/001_clamp/   # a small task in the §15.1 format, for the bench tests only
│   ├── test_sandbox_security.py   # §8.5 bad programs (needs Docker, marked)
│   └── test_graph_fake_llm.py     # end-to-end flow with a fake LLM
└── runs/                          # .gitignore
```

---

## 13. Configuration (`config.yaml`)

```yaml
workflow:
  max_attempts: 3
  max_spec_revisions: 2
  max_disputes_per_test: 2         # once reached, the test becomes "contested" (§5.3)
  require_spec_approval: true
  stagnation_detection: true
  recursion_limit: 30
  token_budget_per_run: 120000     # exceeding it marks the run "aborted" (§9.6); worst case ~102K

# Each role: ordered list = primary + fallbacks (§9.4, §9.7). Developer and QA order from the
# model tournament (28 Nov 2026, §9.5); the Analyst keeps the starting assignment.
# Model ids checked against each provider's /models list.
# A model whose provider has no API key in .env is skipped with a warning.
# "family": Developer and QA never use the same family in one run (§9.4).
# structured_method: verified per role with `python -m devteam.llm.probe` (28 Nov 2026, §9.4).
models:
  analyst:
    - { provider: groq,         model: "openai/gpt-oss-120b",   family: gpt-oss,  temperature: 0.2, max_tokens: 2500, structured_method: function_calling }
    - { provider: google_genai, model: "gemini-3.5-flash-lite", family: gemini,   supports_temperature: false, temperature: 0.2, max_tokens: 2500, structured_method: json_schema }
    - { provider: groq,         model: "openai/gpt-oss-20b",    family: gpt-oss,  temperature: 0.2, max_tokens: 2500, structured_method: json_mode }
    # Nemotron: no valid Spec with any method (probe), commented out
    # Mistral (paid since the free API tier was removed; no key, decision pending):
    # - { provider: mistralai, model: "mistral-medium-latest", family: mistral, temperature: 0.2, max_tokens: 2500, structured_method: function_calling }
  developer:
    - { provider: groq,         model: "openai/gpt-oss-120b",   family: gpt-oss,  temperature: 0.2, fix_temperature: 0.4, max_tokens: 4000, structured_method: json_schema }
    - { provider: deepseek,     model: "deepseek-flash",        family: deepseek, temperature: 0.2, fix_temperature: 0.4, max_tokens: 8000, structured_method: json_mode }
    - { provider: nvidia,       model: "nvidia/nemotron-3.5-lightning-30b-a3b", family: nemotron, temperature: 0.2, fix_temperature: 0.4, max_tokens: 8000, structured_method: function_calling }
    # - { provider: mistralai, model: "codestral-latest", family: mistral, temperature: 0.2, fix_temperature: 0.4, max_tokens: 4000, structured_method: function_calling }
    # - { provider: anthropic, model: "claude-sonnet-5-5", family: claude, max_tokens: 4000, structured_method: json_schema }
  qa:
    # Groq qwen3.8-27b: 1000 output tokens/min, too few for QA (§9.4), commented out
    - { provider: google_genai, model: "gemini-3.5-flash-lite", family: gemini,   temperature: 0.3, max_tokens: 4000, structured_method: json_schema }
    - { provider: groq,         model: "openai/gpt-oss-120b",   family: gpt-oss,  temperature: 0.3, max_tokens: 4000, structured_method: json_mode }
    - { provider: nvidia,       model: "nvidia/nemotron-3.5-lightning-30b-a3b", family: nemotron, temperature: 0.3, max_tokens: 8000, structured_method: function_calling }
    # - { provider: mistralai, model: "mistral-medium-latest", family: mistral, temperature: 0.3, max_tokens: 4000, structured_method: function_calling }
    # - { provider: anthropic, model: "claude-haiku-5-5", family: claude, max_tokens: 4000, structured_method: json_schema }

# Per provider:model ("provider:*" is the default for that provider). rpm/tpm feed the
# client-side buckets, rpd/tpd the daily quota (§9.6). Groq rpd/tpm read from its
# x-ratelimit-* response headers on 28 Nov 2026; update from the consoles when they change.
rate_limits:
  "groq:openai/gpt-oss-120b":           { rpm: 30, tpm: 8000, rpd: 1000, tpd: 200000 }
  "groq:openai/gpt-oss-20b":            { rpm: 30, tpm: 8000, rpd: 1000, tpd: 200000 }
  "groq:qwen/qwen3.8-27b":              { rpm: 30, tpm: 8000, rpd: 1000 }
  "nvidia:*":                           { rpm: 40 }
  "google_genai:gemini-3.5-flash-lite": { rpm: 15, rpd: 500 }
  # DeepSeek publishes no fixed limits (dynamic throttling); its 429s are handled by the retries.
  # "mistralai:*":                      { rpm: 60, tpm: 500000 }

llm:
  request_timeout_s: 120
  max_tries: 3                     # per model for 429/transient errors, then the next model
  max_retry_wait_s: 60             # a longer retry-after skips to the next model instead
  daily_limit_margin: 0.9          # past 90% of rpd/tpd a model moves to the end of its chain for the day
  quota_db: "runs/quota.sqlite"


sandbox:
  backend: docker                   # docker | subprocess (development only)
  image: "devteam-sandbox:2"        # :2 since Phase 3c (tests-only mode); rebuild with sandbox build
  total_timeout_s: 60
  per_test_timeout_s: 5
  memory: "256m"
  cpus: 1
  pids_limit: 64
  tmpfs_size: "64m"
  max_output_bytes: 65536
  log_max_size: "1m"

policy:
  allowed_imports: stdlib           # v2: [stdlib, "numpy", ...]
  banned_modules: [os, subprocess, socket, shutil, ctypes, multiprocessing, threading, importlib, pickle, signal, pathlib]
  mypy_strict: true

benchmark:
  repeats: 3                        # how many times each task runs (§15)
  require_spec_approval: false      # no approval in the benchmark → examples_trusted = False
```

> Every model id is checked at start-up against the provider's `/models` endpoint (`devteam models probe`). If a configured model is not listed, the app warns before starting. This gives early warning about model removals.
>
> `sys` was removed from the banned list in v1.2 (for legitimate uses such as `sys.maxsize` and `sys.setrecursionlimit`). `pathlib` was added because v1 has no file system access (§1.2). The banned list is not a security boundary; it is early feedback (§5.2).

---

## 14. Technology stack

| Layer | Choice | Note |
|---|---|---|
| Language | Python 3.12 | |
| Dependencies | `pip` + `requirements.txt` (pinned versions), `pyproject.toml` for package metadata and tool settings | Standard tooling, nothing extra to install |
| Orchestration | `langgraph`, `langgraph-checkpoint-sqlite` | |
| LLM interface | `langchain`, `langchain-mistralai`, `langchain-groq`, `langchain-openai` (for NVIDIA NIM), `langchain-google-genai`; optional: `langchain-deepseek`, `langchain-anthropic` | Provider-agnostic via `init_chat_model` |
| Schemas / config | `pydantic`, `pydantic-settings`, `pyyaml` | |
| Sandbox | Docker Desktop + `docker` (Python SDK) | |
| Inside the container | `pytest`, `pytest-timeout`, `ruff`, `mypy` | |
| Resilience | `tenacity` | 429 / transient errors |
| CLI | `typer`, `rich` | |
| UI | `streamlit` | Rationale in §10.3 |
| Project's own quality | `pytest`, `ruff`, `mypy`, `pre-commit`, GitHub Actions | The project must follow the rules it imposes; CI also runs the Docker acceptance tests (v1.18) |
| Tracing (optional) | LangSmith | |

---

## 15. Evaluation (benchmark)

"Tests passed" means **it passed the tests it wrote itself**. The real question is whether the code is actually correct. To measure that:

### 15.1 Task set
- **20 tasks** at three difficulty levels: 7 easy (word counting, palindrome), 8 medium (Roman numeral conversion and validation, interval merging, simple expression parsing), 5 hard (a function with LRU-like logic, calendar overlap, Dijkstra).
- Every task has a `hidden_test.py`. We write these tests (AI assistance is fine, but they must be **reviewed by a human**). The system never sees them.
- Hidden tests call the function by the name fixed in the task file, not by the name in the spec. Therefore in benchmark mode the Analyst is **given** the `function_name` and signature. What is measured is the correctness of the logic, not "naming consistency".
- Hidden tests run after the run finishes, in a **separate, clean container**, with only the generated `solution.py` + `hidden_test.py`.
- There is no spec approval in the benchmark, so it runs with `examples_trusted = False` (§4.2, §5.3).

**Task format (the contract for Phase 6a; fixed in Phase 3c, loaded by `devteam.bench.tasks`).** One folder per task under `benchmark/tasks/`:

```
benchmark/tasks/007_roman_to_int/      # NNN_short_name: three digits, then snake_case
├── task.yaml
├── hidden_test.py
├── reference.py
└── mutants/
    ├── m1_subtractive_pairs.py        # any *.py name; a short hint of the bug helps
    ├── m2_no_validation.py
    └── m3_lowercase_accepted.py
```

```yaml
# task.yaml (no other keys are allowed)
request: "a function that converts a Roman numeral string to an integer and raises ValueError for invalid input"
difficulty: medium                     # easy | medium | hard
category: parsing                      # free text: strings, numbers, parsing, collections, graphs, ...
function_name: roman_to_int
signature: "def roman_to_int(s: str) -> int"   # every parameter and the return value annotated
```

| File | Rules |
|---|---|
| `task.yaml` | `request` is exactly what the system receives (one sentence, as a user would type it). `signature` is forced on the Analyst in benchmark mode, so it must be a valid `def` line whose name is `function_name`, with type annotations on every parameter and on the return value |
| `hidden_test.py` | pytest tests that import `from solution import <function_name>` (every file under test is copied in as `solution.py`). Only the standard library and `pytest`. Deterministic and fast (well under a second per test: the per-test timeout is 5 s). Test only behavior the `request` states or that any reasonable reading implies; a detail the request leaves open (e.g. tie order) must not be tested |
| `reference.py` | A hand-written correct solution, standard library only, defining `function_name` at top level. It must pass **every** hidden test |
| `mutants/*.py` | Copies of the reference with **one** deliberate bug each (off-by-one boundary, wrong ordering, missing exception, ...), same name and signature. Each must fail **at least one** hidden test. The tournament needs 3 per task |

`python -m devteam.bench.tasks check` loads every task (folder name, `task.yaml` schema, imports, function definitions, mutants not identical to the reference) and runs the reference and every mutant against `hidden_test.py` in the sandbox: this is the Phase 6a exit criterion. Hidden tests, reference and mutant runs use the sandbox's tests-only mode (§5.2): no lint or type stage, only pytest on `hidden_test.py` (or QA's tests), so the score measures behavior. The hidden score of a run is `passed / total`, where `total` is the number of hidden tests the reference passes (code that does not even import scores 0 of that total).

### 15.2 Configurations (ablation)

| Code | Configuration | What it proves |
|---|---|---|
| B0 | Single LLM call, code only | Baseline |
| B1 | Single agent: code + tests + fix loop | Contribution of the loop |
| F-see | Full system, but QA **sees the code**: it writes its tests after the Developer, with the code in its prompt (`workflow.qa_sees_code`; the `*_see` prompts differ from F's only by the code) | Experimental evidence for §2 item 1 |
| F | Full system (this design) | Main result |
| F-noex | Full system, example tests off | Contribution of the example tests |

### 15.3 Repetition and statistics
- LLM output is not deterministic, so every (task, configuration) pair runs **3 times**.
- Reported value: mean ± standard deviation of the success rate (over the 3 repetitions), plus a per-task "passed k out of 3" table.
- Differences between configurations are compared pairwise on the same tasks (e.g. per-task difference and a sign test for F vs F-see). With 20 tasks statistical power is limited; the report says so explicitly.

### 15.4 Quota and cost budget

| Item | Calculation | Total |
|---|---|---|
| Number of runs | 20 tasks × 5 configurations × 3 repetitions | 300 runs |
| Tokens (full system) | ~20K tokens / run (B0 much less) | ~5M tokens |
| Groq capacity | 200K tokens/day/model | Groq handles ~10 runs a day; **it cannot carry the benchmark** |
| Mistral capacity | ~1 billion tokens/month, ~1 request/s | Easily carries most of the load |

**Plan:** During the benchmark the Analyst role also moves to Mistral (or NIM); Groq stays a fallback only. If that is still not enough, or time gets tight, a $5 DeepSeek top-up is made (300 runs ≈ $1–3). The benchmark starts at least 7 days before delivery; because of quotas it may take 2–3 days.

> **Open (28 Nov 2026):** this plan still rests on Mistral, whose free API tier is gone (§9.2), and Groq's qwen model is limited to 1000 output tokens per minute (§9.4). Without Mistral, the free pool (Groq ~200K tokens/day per model, NIM by requests, Gemini 500 requests/day) cannot carry ~5M tokens in 2–3 days. The plan has to be revised with the Mistral decision: paying for Mistral, a larger DeepSeek top-up, or fewer repetitions/configurations (§16 cut list).

**Measured in the tournament (28 Nov 2026, §9.5).** A full-system run took **~7K tokens** (6.6K over all 108 runs, 7.1K over the passed ones; easy 6.7K, medium 7.1K, hard 7.7K) and ~3 calls, far below the ~20K assumed above. Per call: Analyst ~1.5K, Developer ~2.2K (`gpt-oss-120b`) to ~3.3K (`deepseek-flash`), QA ~1.5K (Gemini) to ~2.7K (`gpt-oss-120b`). Only 5 of 108 runs had a fix round, so harder tasks may cost more.

*Estimate for 6b* (20 tasks × 5 configurations × 3 repetitions, §9.4 assignment): F, F-see and F-noex 180 runs × ~7K ≈ 1.3M; B1 60 runs × ~5K ≈ 0.3M; B0 60 runs × ~2.5K ≈ 0.15M. Total **~1.7M tokens and ~700 requests**, or ~2.5M / ~1,100 with a 50% margin for fix rounds on the new tasks.

| Load | Amount (expected) | Daily limit | Days on that model alone |
|---|---|---|---|
| Developer on Groq `gpt-oss-120b` | ~730K tokens (300 runs × ~1.1 calls × 2.2K) | 200K tokens | ~4 |
| Analyst on Groq `gpt-oss-20b` | ~360K tokens (240 runs × 1.5K) | 200K tokens | ~2 (about half of its calls fall back to Gemini) |
| QA on Gemini Flash-Lite + Analyst fallback | ~220 + ~120 requests | 500 requests | 1 |
| DeepSeek (Developer overflow past 90% of Groq's day) | ~0.5M tokens if 6b is done in one day | none (paid) | — |

*Options (no decision yet; the team decides):*
1. **Current config + the existing DeepSeek credit:** Groq carries ~180K Developer tokens a day, DeepSeek the rest automatically (§9.6). 6b fits in **1–2 days**; DeepSeek cost ~$0.1–0.5 for ~0.5M tokens ($0.14 / $0.28 per 1M, up to $0.30 / $1.20 at peak hours), inside the ~$2 credit. Even all ~2.5M tokens on DeepSeek would be ~$0.5–2.
2. **DeepSeek top-up ($5):** only as a safety margin for option 1, or to run every role on DeepSeek if the free providers fail during 6b.
3. **Mistral paid:** not needed for capacity with these numbers; only worth it as an extra model family (a fourth fallback). Its price was not checked here.
4. **Free pool only (no DeepSeek):** ~4 days, bounded by Groq's 200K tokens/day for the Developer; the Developer's next free fallback (Nemotron) failed 61% of its tournament runs.
5. **Fewer runs (§16 cut list, §19):** 2 repetitions → 200 runs ≈ 1.1M tokens (~3 days free only, 1 day with DeepSeek); without F-noex → 240 runs ≈ 1.4M tokens.

### 15.5 Metrics
- **Success rate on hidden tests** (main metric, mean ± std)
- Success rate on the system's own tests → the gap between the two is the "self-deception rate"
- Average number of fix rounds, total tokens, total time
- Distribution of failure types (which stage failed), number of `contested` tests

Results are written to `benchmark/results/` as CSV. A chart with error bars is produced for the report and the presentation.

### 15.6 Results (Phase 6b, 5 Dec 2026)

`benchmark/results/bench.csv` (300 rows), `summary.md` (all tables) and `bench_chart.png`, regenerated with `python tools/bench_report.py`.

**Setup and deviations from the plan.**
- The 300 runs were done in one session with five parallel `bench run` processes. Each had its own Groq account key, its own `llm.quota_db` and its own CSV (4 tasks per process); the CSVs were merged afterwards. Gemini (one key; QA and the Analyst fallback) was limited to 3 requests/min per process, so the five together stayed under the free 15/min.
- No NVIDIA key was set, so Nemotron was skipped in every chain, and DeepSeek had no balance (402). In practice the Developer chain was `gpt-oss-120b` alone and the QA chain Gemini alone. Every row was checked: Developer `gpt-oss-120b` and QA Gemini in every run that reached them; Analyst `gpt-oss-20b` (134 runs) or Gemini (61). Two F-see rows from 4 Dec whose QA had fallen back to Nemotron were removed and run again.
- One key reached Groq's 200K tokens/day; the runner stopped without writing a row (§9.6) and the last 7 runs of that process were finished with another key.

| Config | Runs | Aborted | Pass every hidden test (mean ± std over reps) | Wilson 95% | Hidden tests passed | Own pass | Self-deception | Fix rounds | Tokens / run | Time / run |
|---|---|---|---|---|---|---|---|---|---|---|
| B0 | 60 | 0 | 97% ± 3 | 89–99% | 99.8% | — | — | 0.00 | 1,160 | 4 s |
| B1 | 60 | 8 | 87% ± 3 | 76–93% | 89.7% | 87% | 4% | 0.17 | 2,902 | 14 s |
| F-noex | 60 | 4 | 92% ± 8 | 82–96% | 93.2% | 88% | 2% | 0.28 | 7,929 | 30 s |
| F-see | 60 | 6 | 87% ± 3 | 76–93% | 89.7% | 82% | 2% | 0.32 | 9,380 | 34 s |
| F | 60 | 6 | 90% ± 10 | 80–95% | 91.6% | 88% | 2% | 0.10 | 6,879 | 21 s |

- **Success criterion 1 (§1.3, ≥ 80%)** is met by every configuration; F reaches 90% ± 10.
- **Success criterion 2 (full system better than a single call) is not met:** B0 scores highest. The tasks are easy for `gpt-oss-120b` (ceiling effect): without the aborted runs every configuration is at 96–98%.
- **The losses are mostly aborts** (24 of 300): 15 invalid outputs after the repair call (9 Analyst `Spec`, 6 Developer or solo agent) and 9 `all_models_failed` where Groq answered 400 "Failed to generate JSON" and no fallback was left (DeepSeek 402, Nemotron without key). B0 makes a single call; the multi-call configurations have more chances to meet a malformed answer. A working fallback would likely remove part of these aborts; this is the main limitation of the run.
- **F vs F-see (§2 item 1):** F is better on 7 tasks, F-see on 3, 10 ties; sign test p = 0.34. The direction agrees with the thesis, but with 20 tasks it is not significant. F-see has the lowest own-pass rate (82%) and the highest token use.
- **Example tests (F vs F-noex):** no measurable difference (3 vs 4 tasks, p = 1.0). B1 vs B0: B0 better on 6 tasks, B1 on none (p = 0.03), again through B1's aborts.
- **Self-deception:** 5 runs reported a pass but failed a hidden test (B1 019 twice, F 012, F-noex 003, F-see 003), 2–4% per configuration. 3 tests were marked `contested`.
- To separate the configurations, Phase 7 can use harder tasks or a weaker Developer model, address the Analyst `Spec` failures in the prompt, and repeat the run with a working Developer fallback.

### 15.7 Re-run (Phase 7, 10 Dec 2026)

Phase 6b lost 24 of 300 runs to aborts, and B0 came out on top mostly through them (§15.6). Since then the Developer chain has working fallbacks (NVIDIA key set, DeepSeek answering again), an answer that stays invalid after the repair call moves on to the next model instead of aborting (v1.17), the Analyst chain starts with `gpt-oss-120b` (`function_calling`) instead of `gpt-oss-20b` (v1.15, v1.16), and the Analyst prompt and the `json_mode` instructions address the two `Spec` failure forms (v1.17). The re-run measures the system as it is now.

`benchmark/results/rerun/bench.csv` (180 rows), `summary.md` and `bench_chart.png`, written by `python tools/bench_rerun.py` (or regenerated with `python tools/bench_report.py runs/rerun/bench_1.csv --out benchmark/results/rerun --title "Phase 7 re-run"`). The Phase 6b files are unchanged.

**Setup and deviations from the plan.**
- B0, B1 and F, all 20 tasks, 3 repetitions: 180 runs on 10 Dec 2026 between 13:19 and 15:29 UTC. F-see and F-noex were not repeated: the F vs F-see comparison stays the one of §15.6, where both ran with the same system.
- Only **one Groq key** was used, so a single process ran all 180 runs. Groq's limits were reached during the run (429), and from then on the chains fell back as designed. The `models` column shows who answered each run:

| Config | Developer `gpt-oss-120b` (Groq) | Developer DeepSeek V4 Flash | Developer Nemotron (alone or before DeepSeek) |
|---|---|---|---|
| B0 | 26 | 33 | 1 |
| B1 | 22 | 33 | 5 |
| F | 17 | 43 | 0 |

  In F the Analyst was Gemini Flash-Lite in 50 runs, `gpt-oss-120b` in 7, `gpt-oss-20b` in 2 and both Gemini and `gpt-oss-120b` in 1; QA was Gemini (Nemotron in 5 runs while Gemini answered 503). In Phase 6b the Developer was `gpt-oss-120b` in every run, so **the two runs differ in the model mix as well as in the code**.
- Four times all models of a chain failed with transient errors at once (Groq 429, Gemini 503); the runner stopped without writing a row, as in 6b (§9.6), and the run was done again when the script was started again.

| Config | Runs | Aborted | Pass every hidden test (mean ± std over reps) | Wilson 95% | Hidden tests passed | Own pass | Self-deception | Fix rounds | Tokens / run | Time / run |
|---|---|---|---|---|---|---|---|---|---|---|
| B0 | 60 | 0 | 98% ± 3 | 91–100% | 99.9% | — | — | 0.00 | 1,593 | 11 s |
| B1 | 60 | 0 | 100% ± 0 | 94–100% | 100.0% | 98% | 0% | 0.22 | 5,666 | 34 s |
| F | 60 | 0 | 100% ± 0 | 94–100% | 100.0% | 100% | 0% | 0.05 | 6,922 | 32 s |

Same three configurations in Phase 6b, for comparison: B0 97%, B1 87% (8 aborts), F 90% (6 aborts).

- **No aborts** in 180 runs (Phase 6b: 14 of the 180 runs of B0, B1 and F). This is the clearest effect of the changes: the 6b losses came from invalid outputs and from chains with no working fallback, and neither happened here.
- **Success criterion 2 (full system better than a single call) is still not shown.** F vs B0 per task: F better on 1 task (003), B0 on none, 19 ties; sign test p = 1.0. The direction has turned (in 6b B0 led), but every configuration is at the ceiling: the only run of the three configurations that missed a hidden test is B0 on 003 rep 2 (`gpt-oss-120b`, the empty string was not rejected).
- **Per Developer model**, the picture is the same: with `gpt-oss-120b` B0 25/26, B1 22/22, F 17/17; with DeepSeek all 109 runs passed every hidden test. The difference between 6b and the re-run therefore cannot be put down to the model alone or to the code alone; what both groups show is that no run was lost to an abort.
- **Self-deception 0%** in B1 and F (6b: 2–4%). One B1 run (012 rep 1) ended `failed` after 3 fix rounds although its code passed every hidden test: its own tests were wrong, which is why B1's own-pass rate is 98%.
- **F needs fewer fix rounds than B1** (0.05 vs 0.22 per run) at a similar cost (6.9K vs 5.7K tokens, about 30 s). B0 is about 4× cheaper.
- **Cost rose against 6b** (B0 1.2K → 1.6K, B1 2.9K → 5.7K tokens per run) because DeepSeek's answers are longer than those of `gpt-oss-120b` (B0 with DeepSeek 1,819 tokens per run, with Groq 1,202), and the fallbacks add calls.
- **Limitations:** one key instead of five, so the model mix is not the one of 6b and differs a little between the configurations (F had DeepSeek more often); the Analyst prompt of v1.17 was used by `gpt-oss-120b` in only 7 F runs, so the absence of `Spec` failures also reflects the new chain order (Gemini before `gpt-oss-20b`); with 20 tasks at the ceiling, the benchmark cannot separate the configurations. Harder tasks or a weaker Developer model would be needed for that.

---

## 16. Development plan

With AI assistance each phase will probably take less time than estimated. **Exit criteria**, not the calendar, are what count. A phase is not left until its criteria are met. The weeks are targets only.

| Phase | Target week | Owner | Content | Exit criterion |
|---|---|---|---|---|
| **0. Setup** ✅ | Week 1 (26–29 Nov) | Both | Repo, `pyproject.toml`, `requirements.txt`, `pre-commit`, `.env`, API keys (Mistral, Groq, NVIDIA NIM, Gemini), Docker check | `pip install -r requirements.txt` and `pytest` work; `docker run hello-world` works; a test request to every provider returns |
| **1. Sandbox** ✅ | Weeks 1–2 | **A** | `sandbox.Dockerfile`, `runner.py`, `DockerSandbox`, report parsing | Hand-written correct code "passes", buggy code returns the right `stage_failed`; all 9 bad programs in §8.5 are harmless |
| **2. Graph skeleton** ✅ | Weeks 1–2 | **B** | `schemas`, `state`, `routing`, `graph`, example test generator; **fake LLM** (scripted answers) | One test per routing branch; with the fake LLM the scenarios "passed first time", "passed in round 2", "failed after 3 rounds", "dispute accepted", "dispute → contested", "stagnation" run end to end; no money spent |
| **6a. Benchmark tasks** | Weeks 1–3 (parallel) | **A** | 20 tasks in the §15.1 format (`task.yaml`, `hidden_test.py`, `reference.py`, `mutants/`); first the 6 tournament tasks (2 easy, 2 medium, 2 hard, 3 mutants each), then the **real tournament run and the model choice per role** (moved here from Phase 3), then the other 14 tasks. *6 tournament tasks, human review, tournament run and model choice done 28 Nov 2026 (§9.5); the other 14 tasks written and used in the Phase 6b run (5 Dec 2026); the human review of the hidden tests of tasks 010–020 is still open* | `python -m devteam.bench.tasks check` passes: every hidden test passes 100% against the reference solution and every mutant fails at least one hidden test; tournament table produced (`benchmark/results/tournament.csv`) and the winners written to `config.yaml` |
| **3. Real agents** ✅ | Weeks 2–3 (≤ 10 Dec) | **B** | Model factory, rate limiter and quota tracking; **model probe + tournament code** (§9.5); prompts; structured output + repair | Probe run and `structured_method` fixed per model; 5 simple tasks run end to end; token usage is logged; tournament code tested on a fixture task. *The real tournament run and the model choice per role moved to Phase 6a (decision of 28 Nov 2026), because they need the 6 benchmark tasks; until then the §9.4 assignment stays* |
| **4. CLI + persistence** ✅ | Week 3 | **A** | `typer` commands, SQLite checkpoint, spec approval via `interrupt`, output folder and zip | Ready for daily use: `devteam run "..."` does the whole job |
| **6b. Benchmark run** ✅ | Weeks 3–4 (starts 15 Dec at the latest) | **A** | `run_bench.py`, 5 configurations × 3 repetitions. *Done 5 Dec 2026: 300 runs, results in §15.6* | Results table and chart with error bars ready |
| **5. Streamlit** | Weeks 3–4 | **B** | All panels in §10.2 (synchronous streaming model). *5a (main page: request, approval, timeline, verification, result) and 5b (Diff and Prompts tabs, LLM call log, History page) done 28 Nov 2026; UI revision (theme, agent cards, progress row, report download) done 8 Dec 2026. The exit criterion is checked in the Phase 7 demo rehearsal* | The demo scenario (§18) can be played through the UI without interruption |
| **7. Polish** | Week 4 (≤ 22 Dec) | Both | README (setup and architecture), prompt improvements (based on benchmark failures), demo rehearsal, report. *Started 10 Dec 2026: Analyst prompt and next model after an invalid answer (v1.17), sandbox demo command, CI, re-run tooling, README architecture section (v1.18), benchmark re-run done (180 runs, no aborts; §15.7, v1.19); open: the clean-machine check, the demo rehearsal, the report* | Someone following the README on a clean machine gets the system running in 15 minutes |

**Division of work:** A = sandbox, benchmark, CLI (the deterministic, test-heavy side). B = graph, agents, LLM layer, UI. The contract between the two sides is `schemas.py`; it is frozen together at the end of Phase 0.

**What gets cut if time runs short (in order):**
1. The Streamlit history page and the expandable prompt panels (the diff panel and spec approval **stay**).
2. The F-noex configuration.
3. Task count from 20 to 15 (keeping the difficulty mix).
4. **Never cut:** the F vs F-see comparison. It is the project's main thesis.

### If time allows (v2 candidates, in priority order)
1. **Reviewer agent:** after the tests pass, a readability and unnecessary-complexity review. Its contribution is measured with the benchmark.
2. **Property-based tests:** QA is allowed to use `hypothesis` (added to the image).
3. **Coverage threshold:** if `solution.py` coverage with `pytest-cov` is < 90%, feed "missing branches" back to QA.
4. **Whitelisted packages:** `numpy`, `pandas` etc., pre-installed in the image.
5. **Warm container pool:** to reduce container start-up latency on Windows.
6. Support for **multiple public functions / classes**.
7. **VS Code integration:** generate a function from a selected comment (for daily use).

---

## 17. Risks and mitigations

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| Free quotas are not enough | High | Medium | Spread roles across providers, token-bucket limiter, daily quota tracking, fallback chain; benchmark load on Mistral; last resort a $5 DeepSeek top-up (§15.4) |
| A provider removes a model / changes its free tier | High (happened at Groq, Gemini and Cerebras in 2026) | Medium | Model ids in the config; probe at start-up; at least 2 fallbacks from different providers per role |
| Prompts are used for training on free tiers | Certain (Mistral, Gemini) | Low (course work) / Medium (private personal code) | Opt-out on Mistral; paid provider for sensitive work |
| A model breaks structured output | Medium | Medium | Per-model `structured_method`, Pydantic validation + one repair per model, then the next model of the chain + `ast.parse` check |
| Provider-specific API restrictions (e.g. Claude returns 400 for `temperature` or forced `tool_choice`) | Medium | Medium | `supports_temperature` and `structured_method` config fields; verified in the probe step |
| QA and the Developer share the same misunderstanding | Medium | High | Different model families, user-approved example tests, measurement with hidden tests |
| The Analyst's example is wrong and there is no approval (benchmark/`--yes`) | Medium | Medium | `examples_trusted = False` → example tests can be disputed, `contested` mechanism |
| Two agents deadlock on the same test | Medium | Low | `max_disputes_per_test`, `contested` marking (§5.3) |
| The loop produces inconsistent code (fixes one test, breaks another) | Medium | Medium | Keep the best attempt (ratio-based score), "do not break passing tests" rule in the fix prompt, stagnation detection |
| Benchmark results are noisy | High | Medium | 3 repetitions, mean ± std, pairwise per-task comparison (§15.3) |
| Docker Desktop is off / WSL problem | Medium | High | `ping` at start-up, clear error message, `devteam sandbox check` |
| Generated code harms the host | Low | Very high | §8 isolation, no writable host mount, log limit + §8.5 acceptance tests in CI |
| Schedule slips (4 weeks) | Medium | High | Parallel division of work, weekly targets, a pre-agreed cut list (§16) |
| Scope creep | Medium | Medium | v1/v2 split (§1, §16), phase exit criteria |
| Turkish requests confuse the prompts | Low | Low | Prompts in English; user-facing fields in the request's language |

---

## 18. Demo scenario (5–7 minutes)

1. **Easy task, success on the first try** (~1 min): "A function that finds the 5 most frequent words in a text." Show the spec approval screen (assumptions: case, punctuation, ordering on ties). Show the Developer and QA running in parallel, the verification stages and the download.
2. **Medium task, fix loop** (~2 min): "A function that converts a Roman numeral to an integer and raises ValueError on invalid input." Usually one edge case fails on the first try (e.g. `"IIII"`). Show the router sending the work to the Developer and the diff panel. *(In case the LLM gets it right the first time during the live demo, a recording of this scenario is made beforehand; it can be replayed from the checkpoint.)*
3. **Security** (~1 min): `python -m devteam sandbox demo` runs an endless loop, a network connection and `rm -rf /` in the sandbox; each one is stopped and the report line that shows why is printed (`--all` for all nine programs of §8.5).
4. **Results** (~2 min): Two charts with error bars. First Phase 6b (`benchmark/results/bench_chart.png`, five configurations): every configuration meets the ≥ 80% criterion, and the **F vs F-see** comparison, the main thesis (a test writer that sees the code catches fewer bugs): F better on 7 tasks, F-see on 3, p = 0.34, so the direction agrees but is not significant. Then the re-run (`benchmark/results/rerun/bench_chart.png`): after the fallback and invalid-output fixes, 180 runs with **no aborts** (6b: 14 in the same configurations), B0 98%, B1 100%, F 100%, self-deception 0%. Say openly that B0 vs F is not significant (1–0–19, p = 1.0): the tasks are at the ceiling for one call of a strong model, and the full system's gain is robustness and a checked delivery (tests, specification, report), not the score.

---

## 19. Open decisions

| Decision | Default | When it is settled |
|---|---|---|
| Model per role | Tournament result in §9.4 (Developer `gpt-oss-120b`, QA Gemini Flash-Lite; Analyst unchanged) | Settled in Phase 6a (tournament of 28 Nov 2026, §9.5) |
| `structured_method` per model | Probe result in §9.4, §13 | Settled in Phase 3c (probe of 28 Nov 2026); re-run the probe when a model changes (last run 10 Dec 2026, v1.16) |
| Is `mypy --strict` blocking? | Yes | Phase 3; if it causes needless loops, only `--disallow-untyped-defs` |
| Is spec approval on by default? | On (turned off with `--yes` in the CLI) | — |
| Will a paid model be used? | No | Only for the Developer role if the tournament shows a gap of ≥ 10 points on hidden tests with non-overlapping spread ranges (first candidate DeepSeek V4 Flash, then Claude Sonnet 5.5). *Tournament of 28 Nov 2026: DeepSeek V4 Flash and the free `gpt-oss-120b` both 100% ± 0, no gap; DeepSeek stays the first Developer fallback for capacity (§15.4). Claude was not tested (no key)* |
| Benchmark repetitions | 3 | Settled in Phase 6b (5 Dec 2026): 3 repetitions, 300 runs (§15.6); the Phase 7 re-run used the same (180 runs, §15.7) |
| UI | Streamlit, synchronous streaming | Settled (§10.3) |

---

## References

Limits and prices change often. The secondary sources below are readings from September–November 2026. Each provider's own console is authoritative for exact values.

- Groq rate limits (official): https://console.groq.com/docs/rate-limits
- Groq supported models (official): https://console.groq.com/docs/models
- Groq model deprecations (official): https://console.groq.com/docs/deprecations
- Groq free tier limits: https://www.developersdigest.tech/models/free-api/groq
- Mistral Free/Experiment plan (official help page): https://help.mistral.ai/en/articles/455206-how-can-i-try-the-api-for-free-with-the-experiment-plan
- Mistral free tier overview: https://www.developersdigest.tech/models/free-api/mistral
- Gemini free tier limits (October 2026): https://imisofts.com/blog/gemini-api-free-tier-limits/
- Gemini free models (November 2026): https://www.aifreeapi.com/en/posts/google-gemini-api-free-tier
- Cerebras trial tier (official): https://inference-docs.cerebras.ai/support/rate-limits
- NVIDIA NIM FAQ (official): https://docs.api.nvidia.com/nim/docs/faq
- Free LLM API comparison (November 2026): https://www.requesty.ai/blog/free-llm-apis
- DeepSeek pricing (official): https://api-docs.deepseek.com/quick_start/pricing
- Claude pricing and model features (official): https://platform.claude.com/docs/en/about-claude/pricing
- LangGraph documentation (interrupt, checkpointer, parallel branches): https://langchain-ai.github.io/langgraph/
- Docker SDK for Python (`containers.run`, `LogConfig`): https://docker-py.readthedocs.io/
- Streamlit (`st.status`, `st.navigation`): https://docs.streamlit.io/
