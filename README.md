# ai-software-dev

AI Software Development Team (Multi-Agent System): a LangGraph-based multi-agent
system that turns a one-sentence software request into a tested Python function.

Design document: [`docs/ai-software-dev.md`](docs/ai-software-dev.md)

## Status

| Phase | Status |
|---|---|
| 0. Setup | Partial: tooling done (`requirements.txt`, `.env` keys, provider ping, pre-commit, Docker); waiting for a successful ping to every provider |
| **1. Sandbox (Docker)** | **Done** |
| **2. Graph skeleton (fake LLM)** | **Done** |
| 3-7 | Not started |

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

API keys: copy `.env.example` to `.env` and fill in the keys you have (Mistral, Groq,
NVIDIA NIM and Gemini are free, see design §9.2). `.env` is in `.gitignore`; never commit it.
A key left empty means that provider is not used.

```bash
copy .env.example .env               # Windows
cp .env.example .env                 # Linux / macOS
python -m devteam.llm.ping           # one short request to every provider whose key is set
```

`ping` covers Groq, Mistral, NVIDIA NIM, Gemini and DeepSeek (paid, optional). It prints one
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
```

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
| `testing/` | Scripted fake agents and sandbox, demo |
