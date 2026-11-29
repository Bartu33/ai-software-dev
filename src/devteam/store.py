"""Files of a run on disk (design §11).

    runs/
    ├── checkpoints.sqlite          LangGraph checkpoints (resume after an interrupt)
    └── <run_id>/
        ├── run.json                request, status, timestamps, tokens: what `history` lists
        ├── events.jsonl            the event stream, one JSON object per line
        ├── llm/                    one JSON file per LLM call: 001-analyst.json, ...
        ├── output/                solution.py, test_solution.py, test_examples.py,
        │                           SPEC.md, report.json
        └── <run_id>.zip            the output folder as one download
"""

from __future__ import annotations

import json
import re
import shutil
import threading
import zipfile
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from devteam.schemas import EXAMPLES_FILE, SOLUTION_FILE, TESTS_FILE, Spec
from devteam.state import Event, Usage

OUTPUT_FILES = (SOLUTION_FILE, TESTS_FILE, EXAMPLES_FILE, "SPEC.md", "report.json")

# The parallel Developer and QA branches log their calls at the same moment; the lock
# keeps the sequence numbers unique within the process, the exclusive create across them.
_LLM_LOCK = threading.Lock()
_LLM_FILE = re.compile(r"^(\d+)-[\w.-]+\.json$")


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def models_by_role(usage: Sequence[Usage]) -> dict[str, list[str]]:
    roles: dict[str, list[str]] = {}
    for entry in usage:
        models = roles.setdefault(entry["node"], [])
        if entry["model"] not in models:
            models.append(entry["model"])
    return roles


def total_tokens(usage: Sequence[Usage]) -> int:
    return sum(u["input_tokens"] + u["output_tokens"] for u in usage)


def render_spec_md(spec: Spec) -> str:
    lines = [f"# {spec.title}", "", spec.summary, "", "## Signature", "", "```python",
             spec.signature, "```", "", spec.docstring, "", "## Parameters", ""]
    for p in spec.params:
        constraint = f" ({p.constraints})" if p.constraints else ""
        lines.append(f"- `{p.name}: {p.type}`: {p.description}{constraint}")
    lines += ["", "## Returns", "", spec.returns, "", "## Edge cases", ""]
    lines += [f"- {e.description}: {e.expected_behavior}" for e in spec.edge_cases]
    lines += ["", "## Examples", "", "| Call | Result |", "|---|---|"]
    for ex in spec.examples:
        result = f"raises `{ex.raises}`" if ex.raises else f"`{ex.expected}`"
        lines.append(f"| `{ex.call}` | {result} |")
    if spec.assumptions:
        lines += ["", "## Assumptions", ""]
        lines += [f"- {a}" for a in spec.assumptions]
    if spec.allowed_imports:
        lines += ["", "## Allowed imports", "", ", ".join(f"`{m}`" for m in spec.allowed_imports)]
    return "\n".join(lines) + "\n"


class RunStore:
    def __init__(self, runs_dir: str | Path) -> None:
        self.root = Path(runs_dir)

    def dir(self, run_id: str) -> Path:
        return self.root / run_id

    def output_dir(self, run_id: str) -> Path:
        return self.dir(run_id) / "output"

    def zip_path(self, run_id: str) -> Path:
        return self.dir(run_id) / f"{run_id}.zip"

    # --- run.json ----------------------------------------------------------------------

    def save_meta(self, run_id: str, **fields: Any) -> dict[str, Any]:
        """Create or update run.json with `fields`; returns the full record."""
        path = self.dir(run_id) / "run.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        meta = self.load_meta(run_id) or {"run_id": run_id, "created": now()}
        meta.update(fields, updated=now())
        path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        return meta

    def load_meta(self, run_id: str) -> dict[str, Any] | None:
        path = self.dir(run_id) / "run.json"
        if not path.is_file():
            return None
        data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        return data

    def list_runs(self) -> list[dict[str, Any]]:
        """Every run with a run.json, newest first."""
        if not self.root.is_dir():
            return []
        runs = [m for d in self.root.iterdir() if d.is_dir() and (m := self.load_meta(d.name))]
        return sorted(runs, key=lambda m: m.get("created", ""), reverse=True)

    def find(self, prefix: str) -> str | None:
        """Full run id from a unique prefix (like a short git hash)."""
        if self.load_meta(prefix) is not None:
            return prefix
        matches = [m["run_id"] for m in self.list_runs() if m["run_id"].startswith(prefix)]
        return matches[0] if len(matches) == 1 else None

    # --- events ------------------------------------------------------------------------

    def append_event(self, run_id: str, event: Event) -> None:
        path = self.dir(run_id) / "events.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(event, ensure_ascii=False, default=str) + "\n")

    def load_events(self, run_id: str) -> list[dict[str, Any]]:
        path = self.dir(run_id) / "events.jsonl"
        if not path.is_file():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
                if line.strip()]

    # --- LLM calls ---------------------------------------------------------------------

    def llm_dir(self, run_id: str) -> Path:
        return self.dir(run_id) / "llm"

    def write_llm_call(self, run_id: str, record: Mapping[str, Any]) -> Path:
        """Write one call as `llm/<seq>-<node>.json`; `seq` counts the run's calls from 1."""
        folder = self.llm_dir(run_id)
        folder.mkdir(parents=True, exist_ok=True)
        node = re.sub(r"[^\w.-]", "_", str(record.get("node") or "call"))
        with _LLM_LOCK:
            seq = 1 + max((int(m.group(1)) for p in folder.iterdir()
                           if (m := _LLM_FILE.match(p.name))), default=0)
            while True:
                path = folder / f"{seq:03d}-{node}.json"
                text = json.dumps({"seq": seq, **record}, ensure_ascii=False, indent=2,
                                  default=str)
                try:
                    with path.open("x", encoding="utf-8", newline="\n") as f:
                        f.write(text + "\n")
                    return path
                except FileExistsError:  # another process took this number
                    seq += 1

    def load_llm_calls(self, run_id: str) -> list[dict[str, Any]]:
        """The run's logged calls in order; empty for runs from before the call log."""
        folder = self.llm_dir(run_id)
        if not folder.is_dir():
            return []
        calls = [json.loads(p.read_text(encoding="utf-8")) for p in folder.iterdir()
                 if _LLM_FILE.match(p.name)]
        return sorted(calls, key=lambda c: int(c.get("seq", 0)))

    # --- output ------------------------------------------------------------------------

    def write_output(self, run_id: str, state: Mapping[str, Any]) -> Path:
        """Write the output folder and the zip from a finished run's state."""
        final = state.get("final") or {}
        out = self.output_dir(run_id)
        if out.exists():
            shutil.rmtree(out)
        out.mkdir(parents=True)

        usage: list[Usage] = state.get("usage", [])
        report = {
            "run_id": run_id,
            "request": state.get("request"),
            "status": state.get("status"),
            "outcome_reason": state.get("outcome_reason"),
            "label": final.get("label"),
            "attempts": state.get("attempt", 0),
            "contested_tests": state.get("contested_tests", []),
            "aborts": state.get("aborts", []),
            "models": models_by_role(usage),
            "tokens": total_tokens(usage),
            "usage": usage,
            "verification": final.get("report") or {},
        }
        files = {
            SOLUTION_FILE: final.get("code", ""),
            TESTS_FILE: final.get("tests", ""),
            EXAMPLES_FILE: final.get("example_tests", ""),
            "report.json": json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n",
        }
        if state.get("spec"):
            files["SPEC.md"] = render_spec_md(Spec.model_validate(state["spec"]))
        for name, content in files.items():
            (out / name).write_text(content, encoding="utf-8", newline="\n")

        with zipfile.ZipFile(self.zip_path(run_id), "w", zipfile.ZIP_DEFLATED) as zf:
            for name in OUTPUT_FILES:
                if (out / name).is_file():
                    zf.write(out / name, name)
        return out

    def copy_output(self, run_id: str, target: str | Path) -> Path:
        """Copy the output files to `target` (the CLI's --out)."""
        dest = Path(target)
        dest.mkdir(parents=True, exist_ok=True)
        for path in self.output_dir(run_id).iterdir():
            shutil.copy2(path, dest / path.name)
        return dest
