"""One Markdown report of a finished run, for the Result tab's "Download report" button.

No model is called: every section reads what the run already stored, through the same
functions the tabs use (spec, `layout.workspace_files`, `panels.run_verification`,
`panels.result_view`, `diffs.rounds`). Plain data in, text out; missing parts of an old or
aborted run become "not reached" instead of an error.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any, Final

from pydantic import ValidationError

from devteam.schemas import EXAMPLES_FILE, SOLUTION_FILE, TESTS_FILE, Spec
from devteam.store import render_spec_md
from devteam.ui import layout, panels
from devteam.ui.diffs import DiffRound

NOT_REACHED: Final = "_Not reached in this run._"
ROLE_ORDER: Final = ("analyst", "developer", "qa")
FILE_TITLES: Final = (
    (SOLUTION_FILE, "Code"),
    (TESTS_FILE, "QA tests"),
    (EXAMPLES_FILE, "Example tests (generated from the spec, no model)"),
)


def report_filename(run_id: str) -> str:
    return f"report-{run_id}.md"


def _fence(text: str, language: str = "") -> str:
    """A code block whose fence is longer than any backtick run inside the text."""
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}{language}\n{text.rstrip()}\n{fence}"


def _cell(text: Any) -> str:
    """Text safe inside a Markdown table cell."""
    return " ".join(str(text).split()).replace("|", "\\|") or "-"


def _demote(markdown: str) -> str:
    """Two heading levels down (outside code blocks): the spec's title and sections sit
    under the report's "## Spec"."""
    out, in_code = [], False
    for line in markdown.splitlines():
        if line.lstrip().startswith("```"):
            in_code = not in_code
        out.append("##" + line if not in_code and re.match(r"#{1,4} ", line) else line)
    return "\n".join(out)


def _spec(values: Mapping[str, Any]) -> str:
    data = values.get("spec")
    if not data:
        return NOT_REACHED
    try:
        return _demote(render_spec_md(Spec.model_validate(data))).strip()
    except ValidationError:  # an older schema: still show what was stored
        return _fence(str(data), "text")


def _result(values: Mapping[str, Any]) -> list[str]:
    result = panels.result_view(values)
    if result is None:
        return [f"- **Status:** {values.get('status') or 'not finished'}"]
    lines = [f"- **Status:** {result.status}", f"- **Outcome:** {result.label}",
             f"- **Reason:** {result.reason}", f"- **Fix rounds:** {result.attempts}"]
    for abort, data in zip(result.aborts, values.get("aborts", []), strict=False):
        lines.append(f"- **Aborted:** {abort} — {layout.abort_hint(data)}")
    return lines


def _files(values: Mapping[str, Any]) -> list[str]:
    files = layout.workspace_files(values)
    lines: list[str] = []
    for name, title in FILE_TITLES:
        lines += [f"### {title}: `{name}`", ""]
        lines += [_fence(files[name], "python") if name in files else NOT_REACHED, ""]
    return lines


def _verification(values: Mapping[str, Any]) -> list[str]:
    view = panels.run_verification(values)
    if view is None:
        return [NOT_REACHED]
    marks = {"passed": "✓", "failed": "✗", "not_run": "·"}
    lines = [" → ".join(f"{marks[row.mark]} {row.name}" for row in view.stages), "",
             f"**{view.label}** · {view.passed} passed, {view.failed} failed, "
             f"{view.contested} contested", ""]
    if view.tests:
        lines += ["| File | Test | Outcome | Message |", "|---|---|---|---|"]
        lines += [f"| {_cell(t.file)} | {_cell(t.name)} | {_cell(t.outcome)} | "
                  f"{_cell(t.message)} |" for t in view.tests]
        lines.append("")
    if view.diagnostics:
        lines += [f"Error output ({view.failing_file or 'runner'}):", "",
                  _fence(view.diagnostics, "text"), ""]
    if view.style_warnings:
        lines += ["Style warnings (not blocking):", ""]
        lines += [f"- {_cell(w)}" for w in view.style_warnings]
    return lines


def _process(rounds: Sequence[DiffRound]) -> list[str]:
    if not rounds:
        return [NOT_REACHED]
    lines = []
    for found in rounds:
        changes = ", ".join(f"`{c.file}` ({c.author}, +{c.added} -{c.removed})"
                            for c in found.changes) or "no file changed"
        lines.append(f"- **{found.title}:** {changes}")
    return lines


def _cost(values: Mapping[str, Any]) -> list[str]:
    usage: Sequence[Mapping[str, Any]] = values.get("usage") or []
    if not usage:
        return ["_No model call recorded._"]
    roles = list(dict.fromkeys([*ROLE_ORDER, *(str(u.get("node", "")) for u in usage)]))
    lines = ["| Role | Models | Calls | Tokens (in + out) | LLM time |", "|---|---|---|---|---|"]
    total_calls = total_tokens = 0
    total_time = 0.0
    for role in roles:
        calls = [u for u in usage if u.get("node") == role]
        if not calls:
            continue
        models = list(dict.fromkeys(str(u.get("model", "")) for u in calls))
        tokens = sum(int(u.get("input_tokens", 0)) + int(u.get("output_tokens", 0))
                     for u in calls)
        seconds = sum(float(u.get("latency_s", 0.0)) for u in calls)
        total_calls, total_tokens, total_time = (total_calls + len(calls),
                                                  total_tokens + tokens, total_time + seconds)
        name = layout.ROLE_NAMES.get(role, role or "?")
        lines.append(f"| {_cell(name)} | {_cell(', '.join(models))} | {len(calls)} | "
                     f"{tokens:,} | {layout.format_duration(seconds)} |")
    lines.append(f"| **Total** | | **{total_calls}** | **{total_tokens:,}** | "
                 f"**{layout.format_duration(total_time)}** |")
    return lines


def run_report_md(values: Mapping[str, Any], rounds: Sequence[DiffRound] = (), *,
                  created: str | None = None, duration_s: float | None = None) -> str:
    """The whole run in one Markdown text: request, spec, result, files, verification,
    fix rounds and cost. `rounds` comes from `diffs.rounds(session.snapshots(run_id))`."""
    run_id = str(values.get("run_id") or "?")
    mode = values.get("mode")
    head = [f"# Run report · {run_id}", ""]
    meta = [f"- **Run:** `{run_id}`"]
    if created:
        meta.append(f"- **Created:** {created}")
    if mode:
        meta.append("- **Spec approval:** " + ("on" if mode == "interactive" else "off"))
    if duration_s is not None:
        meta.append(f"- **Time:** {layout.format_duration(duration_s)}")
    request = str(values.get("request") or "").strip()
    sections = [
        *head, *meta, "",
        "## Request", "", f"> {' '.join(request.split())}" if request else NOT_REACHED, "",
        "## Result", "", *_result(values), "",
        "## Spec", "", _spec(values), "",
        "## Files", "", *_files(values),
        "## Verification", "", *_verification(values), "",
        "## Process: fix rounds", "", *_process(rounds), "",
        "## Cost", "", *_cost(values), "",
        "---", "_Generated by ai-software-dev from the stored run; no model was called._",
    ]
    return "\n".join(sections).rstrip() + "\n"
