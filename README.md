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
| 3. Real agents | In progress: 3a LLM layer (factory, rate limits, daily quota, run budget) and 3b agents, prompts and run aborts done; 3c probe and tournament not started |
| 4-7 | Not started |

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

## Development

```bash
python -m pytest -q                # tests (Docker tests are skipped if Docker/the image is missing)
python -m pytest -q -m docker      # only the sandbox security tests
python -m ruff check src tests     # lint
python -m mypy                     # type check (--strict)
python -m pre_commit run --all-files   # the same lint + type checks as the git hook
python -m devteam.testing.demo     # show the flow in the terminal with fake agents
python -m devteam.agents.smoke "a function that returns the n-th Fibonacci number"
```

`devteam.agents.smoke` is a temporary developer command: it runs one request end to end with
the real agents and the Docker sandbox, without spec approval (like `--yes`), and prints the
status, the reason, the attempts, the models each role used and the total tokens. It uses
real API quota. The Phase 4 CLI (`devteam run`) replaces it.

## Code layout

| Module | Purpose |
|---|---|
| `schemas.py` | Agent outputs and the verification report (Pydantic) plus contract validators |
| `state.py` | Shared graph state (`DevState`) |
| `ports.py` | Agent and sandbox interfaces; this is where "QA never sees the code" is enforced structurally |
| `routing.py` | Router, stagnation check, best-attempt score, dispute arbitration (pure functions) |
| `graph.py` | Wires the nodes and edges, sets up the checkpointer |
| `nodes/` | Graph nodes that connect the agents and the sandbox to the state |
| `execution/` | Sandbox (Docker + subprocess fallback), the in-container runner and its Dockerfile, report parsing, example test generator, failing test sources |
| `settings.py` | `config.yaml` settings and the API keys from `.env` |
| `llm/ping.py` | One test request per configured provider (Phase 0 check) |
| `llm/factory.py` | Builds the chat models from `config.yaml` and walks each role's fallback chain (retries, family rule) |
| `llm/rate_limit.py`, `llm/quota.py`, `llm/usage.py` | Per-model request/token buckets, daily quota in `runs/quota.sqlite`, per-run token budget |
| `llm/check.py` | One short request per role through its chain, prints the real token usage |
| `llm/runs.py` | Finds the run's context (token budget, Developer/QA families) by run id; rebuilds it from the state after a restart |
| `agents/` | Analyst, Developer and QA on top of the model factory: prompt, structured output, checks, one repair call (`base.py`); `wiring.py` builds the real `Deps`; `smoke.py` is the developer smoke run |
| `prompts/` | The agents' prompts (English, `string.Template` variables), loaded as package data |
| `testing/` | Scripted fake agents and sandbox, demo |
