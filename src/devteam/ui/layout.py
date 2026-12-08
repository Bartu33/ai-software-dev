"""Contents of the page layout (design §10.2): summary strip, step feed, workspace tabs.

The page has a summary strip, the live graph, then two columns: the step feed on the
left and the workspace tabs on the right. Long texts (spec, code, tests, reports) live
only in the tabs; the feed keeps one short line per step.
"""

from __future__ import annotations

import html
import inspect
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Final, Literal, cast, get_args

from devteam.schemas import EXAMPLES_FILE, SOLUTION_FILE, TESTS_FILE, Spec
from devteam.state import Event, Usage
from devteam.store import models_by_role, total_tokens
from devteam.ui import theme
from devteam.ui.panels import GROUPS, MESSAGE_LIMIT, agent_inputs, agent_summary, truncate

# The workspace tabs, in order. A new tab is one more name here and one more draw
# function in the page (`TAB_DRAWERS` in app/run.py).
TABS: Final = ("Spec", "Code", "Tests", "Verification", "Diff", "Prompts", "Result")

Badge = Literal["running", "waiting for approval", "passed", "failed", "contested", "paused"]
BadgeColor = Literal["blue", "yellow", "green", "red", "orange", "gray"]
BADGE_COLORS: Final[dict[Badge, BadgeColor]] = {
    badge: cast(BadgeColor, theme.BADGE_COLORS[badge]) for badge in get_args(Badge)
}
STEP_LINE_LIMIT: Final = 90


def one_line(text: str, limit: int = STEP_LINE_LIMIT) -> str:
    line = " ".join(text.split())
    return line if len(line) <= limit else line[: limit - 1] + "…"


def heading_html(title: str, level: int = 3) -> str:
    """A section heading of the page (§5.2): level 3 for a region, 4 inside a tab."""
    css_class = "dt-h" if level <= 3 else "dt-h4"
    return (f'<div class="{css_class}" role="heading" aria-level="{level}">'
            f"{html.escape(title)}</div>")


# --- summary strip -------------------------------------------------------------------


def badge(values: Mapping[str, Any], *, phase: str, live: bool) -> Badge:
    """`phase` is `flow.Phase`; `live` while the run streams in this page."""
    if live:
        return "running"
    if phase == "awaiting_approval":
        return "waiting for approval"
    if phase != "finished":
        return "paused"  # stopped mid-run; Continue resumes it
    if values.get("status") == "passed":
        return "contested" if values.get("outcome_reason") == "passed_with_contested" \
            else "passed"
    return "failed"  # failed or aborted


ROLE_NAMES: Final = {"analyst": "Analyst", "developer": "Developer", "qa": "QA"}
ARROW: Final = "\N{RIGHTWARDS ARROW}"  # fallback order within a role


def format_duration(seconds: float) -> str:
    """'58.8 s' under a minute, else '1 m 34 s'."""
    if seconds < 60:
        return f"{seconds:.1f} s"
    minutes, secs = divmod(round(seconds), 60)
    return f"{minutes} m {secs} s"


def short_model(model: str) -> str:
    """`groq:openai/gpt-oss-20b` -> `gpt-oss-20b`: no provider, no vendor path."""
    return model.split(":", 1)[-1].rsplit("/", 1)[-1]


@dataclass(frozen=True)
class ModelLine:
    role: str  # "Analyst"
    models: str  # short names in the order they were used, "a → b" after a fallback
    full: str  # provider-qualified names, for the tooltip

    @property
    def label(self) -> str:
        return f"{self.role} · {self.models}"


def model_lines(usage: Sequence[Usage]) -> list[ModelLine]:
    return [ModelLine(role=ROLE_NAMES.get(role, role.title()),
                      models=f" {ARROW} ".join(short_model(m) for m in models),
                      full=f" {ARROW} ".join(models))
            for role, models in models_by_role(usage).items()]


@dataclass(frozen=True)
class Summary:
    badge: Badge
    fix_round: str  # "1/3": fix rounds used of the allowed ones
    tokens: int
    duration: str
    duration_note: str | None  # "LLM time" when only the model time is known
    models: list[ModelLine]


def summary(values: Mapping[str, Any], *, phase: str, live: bool,
            duration_s: float | None = None) -> Summary:
    usage = values.get("usage", [])
    if duration_s:
        duration, note = format_duration(duration_s), None
    else:  # e.g. after a reload: only the model time is stored with the run
        duration, note = format_duration(sum(u["latency_s"] for u in usage)), "LLM time"
    return Summary(
        badge=badge(values, phase=phase, live=live),
        fix_round=f"{values.get('attempt', 0)}/{values.get('max_attempts', 0)}",
        tokens=total_tokens(usage),
        duration=duration,
        duration_note=note,
        models=model_lines(usage),
    )


def _metric(label: str, value: str, note: str | None = None) -> str:
    extra = f'<div class="dt-note">{html.escape(note)}</div>' if note else ""
    return (f'<div class="dt-metric"><div class="dt-label">{html.escape(label)}</div>'
            f'<div class="dt-value">{html.escape(value)}</div>{extra}</div>')


def _metrics(info: Summary) -> str:
    return (_metric("Round", info.fix_round) + _metric("Tokens", f"{info.tokens:,}")
            + _metric("Time", info.duration, info.duration_note))


def metrics_html(info: Summary) -> str:
    """Only the metrics of the strip: the page shows the models on the agent cards."""
    return f'<div class="dt-metrics">{_metrics(info)}</div>'


def top_html(info: Summary, team_html: str) -> str:
    """Metrics and the team strip in one wrapping row (the page's summary card)."""
    return f'<div class="dt-top">{metrics_html(info)}{team_html}</div>'


# Shown under the summary card while a run streams (§5.6).
LIVE_HINT: Final = ("Working. Clicking anything on the page stops the stream; "
                    "Continue picks it up where it stopped.")


def hint_html(text: str) -> str:
    return f'<div class="dt-hint" role="status">{html.escape(text)}</div>'


# --- progress row (§5.12) --------------------------------------------------------------

StageState = Literal["pending", "running", "done", "error", "awaiting"]


@dataclass(frozen=True)
class FlowStage:
    """One step of the progress row: `required` nodes must all be done for the stage to be
    done; `optional` ones (the fix rounds) only add running and error."""

    name: str
    required: tuple[str, ...]
    optional: tuple[str, ...] = ()


FLOW_STAGES: Final = (
    FlowStage("Spec", ("analyst",)),
    FlowStage("Approval", ("spec_review",)),
    FlowStage("Code + tests", ("developer_write", "qa_write", "make_example_tests")),
    FlowStage("Verify", ("verify",), ("developer_fix", "qa_fix")),
    FlowStage("Result", ("finalize",)),
)


@dataclass(frozen=True)
class ProgressStep:
    name: str
    state: StageState
    note: str  # "round 1/3", "skipped" or ""


def stage_state(stage: FlowStage, node_states: Mapping[str, str]) -> StageState:
    """Read from `graph_view.node_states()`; no state of its own (§12.6)."""
    states = [node_states.get(n) for n in (*stage.required, *stage.optional)]
    for state in ("running", "awaiting", "error"):
        if state in states:
            return cast(StageState, state)
    if all(node_states.get(n) == "done" for n in stage.required):
        return "done"
    return "pending"


def progress(node_states: Mapping[str, str], values: Mapping[str, Any]) -> list[ProgressStep]:
    attempt, limit = int(values.get("attempt") or 0), int(values.get("max_attempts") or 0)
    result = []
    for stage in FLOW_STAGES:
        state = stage_state(stage, node_states)
        note = ""
        if stage.name == "Verify" and attempt:
            note = f"round {attempt}/{limit}" if limit else f"round {attempt}"
        elif stage.name == "Approval" and state == "done" and values.get("mode") == "auto":
            note = "skipped"
        result.append(ProgressStep(stage.name, state, note))
    return result


def progress_html(steps: Sequence[ProgressStep]) -> str:
    """The flow as one row: done ✓, the current step highlighted, the rest muted."""
    items = []
    for step in steps:
        icon = theme.STATE_ICONS[step.state]
        current = ' aria-current="step"' if step.state in ("running", "awaiting") else ""
        note = f' <span class="dt-step-note">{html.escape(step.note)}</span>' \
            if step.note else ""
        items.append(
            f'<li class="dt-step dt-step--{step.state}"{current}>'
            f'<span class="dt-step-icon" aria-hidden="true">{icon}</span>'
            f"<span>{html.escape(step.name)}</span>{note}"
            f'<span class="dt-sr">({html.escape(step.state)})</span></li>')
    return f'<ol class="dt-progress" aria-label="Progress">{"".join(items)}</ol>'


def strip_html(info: Summary) -> str:
    """Metrics and model lines as wrapping HTML, styled by the page's `dt-` classes.

    st.metric cuts long values in narrow columns; these move to a second row instead.
    """
    metrics = _metrics(info)
    models = "".join(
        f'<div title="{html.escape(m.full)}"><span class="dt-role">{html.escape(m.role)}'
        f"</span> · {html.escape(m.models)}</div>"
        for m in info.models) or "<div>No model calls yet</div>"
    return (f'<div class="dt-strip"><div class="dt-metrics">{metrics}</div>'
            f'<div class="dt-models">{models}</div></div>')


# --- step feed -----------------------------------------------------------------------


StepState = Literal["done", "failed", "info"]
# The only icon of a step; the page draws it as the expander icon.
STEP_ICONS: Final[dict[StepState, str]] = {
    state: theme.STEP_ICONS[state] for state in get_args(StepState)
}
_STOPPED = re.compile(r"verification stopped at the '([^']+)' stage")


@dataclass
class Step:
    node: str
    agent: str
    state: StepState
    line: str  # one line, shortened
    time: str  # HH:MM:SS
    details: list[str] = field(default_factory=list)

    @property
    def failed(self) -> bool:
        return self.state == "failed"

    @property
    def icon(self) -> str:
        return STEP_ICONS[self.state]

    @property
    def label(self) -> str:
        return f"{self.agent} · {self.line} · {self.time}"


def step_state(ev: Event | Mapping[str, Any]) -> StepState:
    if ev["kind"] == "error" or (ev.get("data") or {}).get("stage_failed"):
        return "failed"  # an error, or a verification round that failed
    return "info" if ev["kind"] == "info" else "done"


def step_message(ev: Event | Mapping[str, Any], agent: str) -> str:
    """The event message without the agent name the label already shows.

    "Verification: lint - verification stopped at the 'lint' stage" becomes
    "lint failed, stopped at 'lint'"; "Developer wrote the first draft" becomes
    "wrote the first draft".
    """
    message = str(ev.get("message", ""))
    for prefix in (f"{agent}: ", f"{agent} "):
        if message.startswith(prefix):
            message = message[len(prefix):]
            break
    if ev["node"] == "verify" and " - " in message:
        stage, label = message.split(" - ", 1)
        label = _STOPPED.sub(r"stopped at '\1'", label)
        failed = (ev.get("data") or {}).get("stage_failed")
        message = f"{stage} failed, {label}" if failed else f"{stage}, {label}"
    return message


def steps(events: Sequence[Event | Mapping[str, Any]], values: Mapping[str, Any]) -> list[Step]:
    """One step per event in time order; an agent's inputs and output go on its latest step.

    The state lists the events of parallel branches in merge order, not time order.
    """
    result: list[Step] = []
    latest: dict[str, Step] = {}
    for ev in sorted(events, key=lambda e: float(e["ts"])):
        node = str(ev["node"])
        key, agent = GROUPS.get(node, (node, node))
        message = step_message(ev, agent)
        step = Step(node=node, agent=agent, state=step_state(ev), line=one_line(message),
                    time=datetime.fromtimestamp(float(ev["ts"])).strftime("%H:%M:%S"))
        if step.line != message:
            step.details.append(truncate(message, MESSAGE_LIMIT))
        result.append(step)
        latest[key] = step
    for key, step in latest.items():
        step.details += agent_inputs(key, values) + agent_summary(key, values)
    return result


# --- graph legend (§12.3) -----------------------------------------------------------

LEGEND: Final[tuple[tuple[str, str], ...]] = (
    ("pending", "Waiting"),
    ("running", "Running"),
    ("done", "Done"),
    ("error", "Error"),
    ("awaiting", "Awaiting approval"),
)


def legend_html() -> str:
    """What the graph's colors and dashed edges mean, as chips next to its title."""
    items = "".join(
        f'<span class="dt-legend-item"><span class="dt-legend-dot dt-legend-dot--{state}" '
        f'aria-hidden="true">{theme.STATE_ICONS[state]}</span>{html.escape(text)}</span>'
        for state, text in LEGEND)
    loops = ('<span class="dt-legend-item"><span class="dt-legend-dash" aria-hidden="true">'
             "</span>fix, dispute and revise rounds</span>")
    return f'<div class="dt-legend" aria-label="Graph legend">{items}{loops}</div>'


GRAPH_TITLE: Final = "Workflow"


def graph_head_html() -> str:
    """Head of the graph card: its title, and the legend on the right."""
    return (f'<div class="dt-card-head">{heading_html(GRAPH_TITLE, 3)}'
            f"{legend_html()}</div>")


# --- page header (§5.2) ---------------------------------------------------------------

PHASE_NOTES: Final[dict[str, str]] = {
    "live": "updates live as each step finishes",
    "awaiting_approval": "waiting for your approval",
    "interrupted": "stopped before it finished",
    "finished": "finished",
}


def run_title(values: Mapping[str, Any]) -> str:
    """The spec's title once there is one, else the request, else 'New run'."""
    spec = values.get("spec") or {}
    if title := str(spec.get("title") or "").strip():
        return title
    return one_line(str(values.get("request") or ""), 80) or "New run"


def page_header_html(title: str, subtitle: str) -> str:
    return (f'<div class="dt-page-head"><div class="dt-page-title" role="heading" '
            f'aria-level="1">{html.escape(title)}</div>'
            f'<div class="dt-page-sub">{html.escape(subtitle)}</div></div>')


def run_header_html(values: Mapping[str, Any], *, phase: str) -> str:
    parts = []
    if run_id := values.get("run_id"):
        parts.append(f"Run {run_id}")
    if mode := values.get("mode"):
        parts.append("spec approval " + ("on" if mode == "interactive" else "off"))
    if note := PHASE_NOTES.get(phase):
        parts.append(note)
    return page_header_html(run_title(values), " · ".join(parts))


# --- empty, error and welcome states (§5.18) -----------------------------------------

# What an empty tab shows: what will appear there, and when.
EMPTY_STATES: Final[dict[str, str]] = {
    "Spec": "No spec yet. The Analyst turns your request into a spec; it appears here "
            "as soon as it is ready.",
    SOLUTION_FILE: "Not written yet. The Developer writes it from the approved spec.",
    TESTS_FILE: "Not written yet. QA writes these tests from the spec alone, without "
                "seeing the code.",
    EXAMPLES_FILE: "Not written yet. These tests are generated from the spec's examples, "
                   "without a model.",
    "Verification": "Nothing verified yet. Once the code and the tests are written, they "
                    "run in the sandbox: syntax, imports, lint, types, then the tests.",
    "Diff": "No code or tests written yet. Each fix round will show up here as a diff "
            "against the round before.",
    "Result": "No result yet. It appears when every test passes or the fix rounds run out.",
}

# Abort reason (state.Abort) -> what the user can do about it.
ABORT_HINTS: Final[dict[str, str]] = {
    "budget_exceeded": "The run used up its token budget (token_budget_per_run in "
                       "config.yaml). Start a new run with a shorter request, or raise "
                       "the budget.",
    "all_models_failed": "No model in the chain could answer. Check the API keys with "
                         "`python -m devteam models ping`, then start a new run.",
    "invalid_agent_output": "The model's answer did not fit the expected format, even "
                            "after one repair. Start the run again; the Prompts tab shows "
                            "the rejected answer.",
}
TRANSIENT_HINT: Final = ("Every model in the chain was busy or out of quota (rate limit, "
                         "server error or timeout). Wait a minute, then start the run again.")
DEFAULT_ABORT_HINT: Final = "Start a new run; the Prompts tab shows the last model calls."


def abort_hint(abort: Mapping[str, Any]) -> str:
    if abort.get("reason") == "all_models_failed" and abort.get("transient"):
        return TRANSIENT_HINT
    return ABORT_HINTS.get(str(abort.get("reason", "")), DEFAULT_ABORT_HINT)


WELCOME_TITLE: Final = "Describe a function, the team builds and tests it"
# An st.info on the page (it names the sidebar), styled as the card's plain subtitle.
WELCOME_NOTE: Final = ("Type a request in the sidebar and press Run. The Analyst writes a "
                       "spec, the Developer and QA work in parallel, and the code is "
                       "verified in an isolated sandbox.")
WELCOME_TEAM: Final = (
    ("analyst", "Analyst", "writes the spec"),
    ("developer", "Developer", "writes the code"),
    ("qa", "QA", "writes the tests"),
)
WELCOME_TRY: Final = "Try one of these"
# Short chip label -> the request it puts into the request box.
EXAMPLES: Final = (
    ("Fibonacci number n", "Write a function that returns the n-th Fibonacci number"),
    ("k most frequent words",
     "Write a function that returns the k most frequent words in a text"),
    ("Roman numeral to integer", "Convert a Roman numeral string to an integer"),
    ("Validate an IBAN", "Check whether a string is a valid IBAN"),
)
EXAMPLE_REQUESTS: Final = tuple(request for _, request in EXAMPLES)


def welcome_head_html(logo: str | None) -> str:
    """Logo (a data URI, or none) and the title of the welcome card."""
    image = (f'<img class="dt-welcome-logo" src="{html.escape(logo)}" alt="ai-software-dev">'
             if logo else "")
    return (f'<div class="dt-welcome-head">{image}<div class="dt-welcome-title" '
            f'role="heading" aria-level="1">{html.escape(WELCOME_TITLE)}</div></div>')


def welcome_team_html(avatars: Mapping[str, str]) -> str:
    """The three agents with what each does; `avatars` maps a role to a data URI."""
    members = []
    for role, name, job in WELCOME_TEAM:
        if src := avatars.get(role):
            picture = f'<img src="{html.escape(src)}" alt="" width="64" height="64">'
        else:
            picture = f'<span class="dt-avatar-initial" aria-hidden="true">{name[:1]}</span>'
        members.append(f'<div class="dt-welcome-member">{picture}{html.escape(name)}<br>'
                       f"{html.escape(job)}</div>")
    return (f'<div class="dt-welcome-team" role="list" aria-label="The team">'
            f'{"".join(members)}</div>'
            f'<div class="dt-welcome-try">{html.escape(WELCOME_TRY)}</div>')


# --- workspace tabs ------------------------------------------------------------------


@dataclass(frozen=True)
class SpecSection:
    title: str
    kind: Literal["code", "text", "table", "bullets"]
    body: Any  # str, or a list of rows / bullets


def spec_sections(spec: Spec) -> list[SpecSection]:
    """Spec tab content; empty parts are left out."""
    sections = [SpecSection("Signature", "code", spec.signature)]
    if description := docstring_description(spec.docstring):
        sections.append(SpecSection("Description", "text", description))
    if spec.params:
        sections.append(SpecSection("Parameters", "table", param_rows(spec)))
    else:
        sections.append(SpecSection("Parameters", "text", "No parameters"))
    sections.append(SpecSection("Returns", "text", spec.returns))
    if spec.examples:
        sections.append(SpecSection("Examples", "table", example_rows(spec)))
    if spec.edge_cases:
        sections.append(SpecSection("Edge cases", "table", edge_case_rows(spec)))
    if spec.assumptions:
        sections.append(SpecSection("Assumptions", "bullets", list(spec.assumptions)))
    return sections


# Docstring section headers; what follows them repeats the spec's own sections.
_SECTIONS: Final = frozenset({
    "args", "arguments", "parameters", "params", "other parameters", "keyword args",
    "keyword arguments", "returns", "return", "yields", "raises", "examples", "example",
    "notes", "note", "attributes", "see also", "references", "warnings",
})
_UNDERLINE = re.compile(r"^\s*(-{3,}|={3,})\s*$")
_FIELD_PREFIXES: Final = (":param", ":type", ":return", ":rtype", ":raise", ">>>")
_QUOTES: Final = ('"""', "'''")


def _unquote(text: str) -> str:
    text = text.strip()
    body = text.lstrip("rRuU")  # r"""...""" as the analyst sometimes writes it
    for quote in _QUOTES:
        if body.startswith(quote):
            body = body[len(quote):]
            return body[:-len(quote)] if body.endswith(quote) else body
    return text


def docstring_description(docstring: str) -> str:
    """Summary and description paragraphs of a docstring: no quotes, and none of the
    Parameters / Returns / Raises / Examples sections (numpydoc, Google or reST)."""
    lines = inspect.cleandoc(_unquote(docstring)).splitlines()
    kept: list[str] = []
    for i, line in enumerate(lines):
        text = line.strip()
        following = lines[i + 1] if i + 1 < len(lines) else ""
        if text and not _UNDERLINE.match(line) and _UNDERLINE.match(following):
            break  # numpydoc header: "Parameters" over "----------"
        if text.endswith(":") and text[:-1].strip().lower() in _SECTIONS:
            break  # Google header: "Args:"
        if text.startswith(_FIELD_PREFIXES):
            break  # reST fields or a doctest
        if not _UNDERLINE.match(line):
            kept.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()


def param_rows(spec: Spec) -> list[dict[str, str]]:
    return [{"Parameter": p.name, "Type": p.type,
             "Description": p.description + (f" ({p.constraints})" if p.constraints else "")}
            for p in spec.params]


def example_rows(spec: Spec) -> list[dict[str, str]]:
    return [{"Call": ex.call,
             "Result": f"raises {ex.raises}" if ex.raises else str(ex.expected),
             "Note": ex.note or ""}
            for ex in spec.examples]


def edge_case_rows(spec: Spec) -> list[dict[str, str]]:
    return [{"Edge case": e.description, "Expected behavior": e.expected_behavior}
            for e in spec.edge_cases]


def shown_spec(values: Mapping[str, Any], pending: Mapping[str, Any] | None) -> Spec | None:
    """The spec waiting for approval, else the run's spec."""
    data = pending["spec"] if pending is not None else values.get("spec")
    return Spec.model_validate(data) if data else None


def workspace_files(values: Mapping[str, Any]) -> dict[str, str]:
    """Files of the Code and Tests tabs: the returned attempt once finished, else the latest."""
    source = values.get("final") or values
    files = {SOLUTION_FILE: source.get("code") or "", TESTS_FILE: source.get("tests") or "",
             EXAMPLES_FILE: source.get("example_tests") or ""}
    return {name: text for name, text in files.items() if text}
