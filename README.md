# ai-software-dev

AI Software Development Team (Multi-Agent System): a LangGraph-based multi-agent
system that turns a one-sentence software request into a tested Python function.

Design document: [`docs/ai-software-dev.md`](docs/ai-software-dev.md)

## Status

| Phase | Status |
|---|---|
| 0. Setup | Partial (`pyproject.toml`, `requirements.txt`, `config.yaml`, Docker; API keys pending) |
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

Always call tools through `python -m ...`. On Windows, Smart App Control / App Control
policies may block the `pip.exe`, `pytest.exe` and similar launchers inside `.venv\Scripts`,
while `python -m pip` and `python -m pytest` work.

Build the sandbox image once (Docker Desktop must be running):

```bash
python -m devteam.execution.sandbox build    # build the image (a few minutes the first time)
python -m devteam.execution.sandbox check    # check Docker and the image
```

## Development

```bash
python -m pytest -q                # tests (Docker tests are skipped if Docker/the image is missing)
python -m pytest -q -m docker      # only the sandbox security tests
python -m ruff check src tests     # lint
python -m mypy                     # type check (--strict)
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
| `testing/` | Scripted fake agents and sandbox, demo |
