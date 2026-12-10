"""Command line interface (design §10.1).

    python -m devteam run "a function that ..."      # with spec approval
    python -m devteam run "..." --yes                # skip spec approval
    python -m devteam run "..." --out ./output --max-attempts 5
    python -m devteam resume <run_id>                # continue a paused/interrupted run
    python -m devteam history                        # past runs
    python -m devteam show <run_id> [--code] [--events] [--llm]
    python -m devteam sandbox build | check
    python -m devteam models ping | check | probe [options]
    python -m devteam bench tasks check | tournament | run [options]

`devteam ...` works too once the package is installed, but on Windows Smart App Control may
block the `devteam.exe` launcher; `python -m devteam ...` always works.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from typing import Annotated, Any

import typer
from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.prompt import Prompt
from rich.status import Status
from rich.table import Table

from devteam.ports import Deps
from devteam.schemas import Spec
from devteam.session import AskSpec, OnEvent, RunResult, Session, SpecAnswer
from devteam.settings import Settings, load_settings
from devteam.state import Event, Mode
from devteam.store import RunStore, models_by_role, total_tokens

app = typer.Typer(add_completion=False, no_args_is_help=True,
                  help="AI Software Development Team: request -> tested Python function.")
sandbox_app = typer.Typer(no_args_is_help=True, help="Build or check the Docker sandbox image.")
models_app = typer.Typer(no_args_is_help=True, help="Check the configured LLM providers.")
bench_app = typer.Typer(no_args_is_help=True,
                        help="Benchmark tasks, model tournament and benchmark run.")
app.add_typer(sandbox_app, name="sandbox")
app.add_typer(models_app, name="models")
app.add_typer(bench_app, name="bench")

console = Console()
PASSTHROUGH = {"allow_extra_args": True, "ignore_unknown_options": True}

ConfigOpt = Annotated[str, typer.Option("--config", help="Path of config.yaml.")]
YesOpt = Annotated[bool, typer.Option("--yes", "-y", help="Skip spec approval.")]
OutOpt = Annotated[str | None, typer.Option("--out", help="Also copy the output files here.")]
MaxAttemptsOpt = Annotated[
    int | None, typer.Option("--max-attempts", min=1, help="Fix rounds (default from config).")
]
ShowCodeOpt = Annotated[bool, typer.Option("--show-code", help="Print solution.py at the end.")]

ICONS = {"end": "[green]✓[/]", "error": "[red]✗[/]", "info": "[dim]·[/]", "start": "[dim]…[/]"}
STATUS_STYLE = {"passed": "green", "failed": "red", "aborted": "red",
                "waiting_for_approval": "yellow", "interrupted": "yellow", "running": "yellow"}


def make_deps(settings: Settings) -> Deps:
    """The real agents and sandbox (tests replace this function)."""
    from devteam.agents.wiring import build_deps
    from devteam.settings import load_api_keys

    return build_deps(settings, load_api_keys())


def make_session(settings: Settings) -> Session:
    return Session(make_deps(settings), settings)


def _open_session(settings: Settings) -> Session:
    """`make_session` with a one-line message instead of a traceback when the sandbox
    is not usable (Docker Desktop not running, image missing or out of date)."""
    from devteam.execution.sandbox import SandboxUnavailable

    try:
        return make_session(settings)
    except SandboxUnavailable as exc:
        console.print(f"[red]Error:[/] {escape(str(exc))}")
        raise typer.Exit(2) from None


# --- rendering -----------------------------------------------------------------------


def render_event(event: Event) -> None:
    icon = ICONS.get(event["kind"], " ")
    if (event.get("data") or {}).get("stage_failed"):  # a verification round that failed
        icon = "[yellow]✗[/]"
    console.print(f"{icon} [bold]{event['node']:<18}[/] {escape(event['message'])}")


def render_spec(spec: Spec, revision: int) -> None:
    title = f"Specification: {escape(spec.title)}"
    if revision:
        title += f" (revision {revision})"
    console.print(Panel(f"{escape(spec.summary)}\n\n[bold]{escape(spec.signature)}[/]",
                        title=title, expand=False))
    params = Table("Parameter", "Type", "Description", title="Parameters", title_justify="left")
    for p in spec.params:
        detail = p.description + (f" ({p.constraints})" if p.constraints else "")
        params.add_row(p.name, escape(p.type), escape(detail))
    console.print(params)
    console.print(f"[bold]Returns:[/] {escape(spec.returns)}")
    edges = Table("Edge case", "Expected behavior", title="Edge cases", title_justify="left")
    for e in spec.edge_cases:
        edges.add_row(escape(e.description), escape(e.expected_behavior))
    console.print(edges)
    examples = Table("Call", "Result", title="Examples", title_justify="left")
    for ex in spec.examples:
        result = f"raises {ex.raises}" if ex.raises else str(ex.expected)
        examples.add_row(escape(ex.call), escape(result))
    console.print(examples)
    if spec.assumptions:
        console.print("[bold]Assumptions:[/]")
        for a in spec.assumptions:
            console.print(f"  - {escape(a)}")


def ask_spec_interactive(payload: dict[str, Any]) -> SpecAnswer:
    render_spec(Spec.model_validate(payload["spec"]), int(payload.get("revision", 0)))
    # "\\[" keeps rich from reading [a] as a markup tag
    choice = Prompt.ask(
        "[bold]Approve the spec?[/] \\[a]pprove / \\[r]evise / \\[q]uit (resume later)",
        choices=["a", "r", "q"], default="a", case_sensitive=False,
    )
    choice = choice.lower()
    if choice == "a":
        return {"approved": True}
    if choice == "q":
        return None
    feedback = Prompt.ask("What should change?")
    return {"approved": False, "feedback": feedback}


def render_summary(result: RunResult, store: RunStore) -> None:
    values = result.state
    usage = values.get("usage", [])
    final = values.get("final") or {}
    table = Table(show_header=False, box=None, padding=(0, 2))
    status = result.status if result.outcome == "finished" else "waiting_for_approval"
    style = STATUS_STYLE.get(status, "")
    table.add_row("run", result.run_id)
    table.add_row("status", f"[{style}]{status}[/]" if style else status)
    if result.outcome == "finished":
        table.add_row("reason", str(values.get("outcome_reason", "")))
        table.add_row("result", escape(str(final.get("label", "-"))))
        table.add_row("attempts", str(values.get("attempt", 0)))
        for abort in values.get("aborts", []):
            table.add_row("aborted", escape(f"{abort['node']}: {abort['message']}"))
    for role, models in models_by_role(usage).items():
        table.add_row(role, ", ".join(models))
    table.add_row("tokens", f"{total_tokens(usage)} in {len(usage)} calls")
    if result.duration_s:
        table.add_row("time", f"{result.duration_s:.1f}s")
    if result.output_dir is not None:
        table.add_row("output", str(result.output_dir))
        table.add_row("zip", str(store.zip_path(result.run_id)))
    if result.outcome == "paused":
        table.add_row("resume", f"python -m devteam resume {result.run_id}")
    console.print(table)


def _approve_all(payload: dict[str, Any]) -> SpecAnswer:
    return {"approved": True}


def _with_spinner(action: Callable[[OnEvent, AskSpec], RunResult], ask: AskSpec) -> RunResult:
    """Run `action` with a spinner that pauses while the user answers the spec question."""
    status = Status("working...", console=console)

    def on_event(event: Event) -> None:
        render_event(event)

    def ask_spec(payload: dict[str, Any]) -> SpecAnswer:
        status.stop()
        try:
            return ask(payload)
        finally:
            status.start()

    status.start()
    try:
        return action(on_event, ask_spec)
    finally:
        status.stop()


def _finish(result: RunResult, session: Session, out: str | None, show_code: bool) -> None:
    if result.outcome == "finished" and out and result.output_dir is not None:
        session.store.copy_output(result.run_id, out)
        console.print(f"Copied the output files to {out}")
    if show_code and (code := (result.state.get("final") or {}).get("code")):
        console.print(Panel(escape(code), title="solution.py", expand=False))
    console.print()
    render_summary(result, session.store)
    if result.outcome == "finished" and result.status != "passed":
        raise typer.Exit(1)


def _load(config: str, max_attempts: int | None = None) -> Settings:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    settings = load_settings(config)
    if max_attempts is not None:
        workflow = settings.workflow.model_copy(update={"max_attempts": max_attempts})
        settings = settings.model_copy(update={"workflow": workflow})
    return settings


def _interrupted(run_id: str | None) -> typer.Exit:
    hint = f" Resume it with: python -m devteam resume {run_id}" if run_id else ""
    console.print(f"\n[yellow]Interrupted.[/]{hint}")
    return typer.Exit(130)


# --- run / resume ---------------------------------------------------------------------


@app.command()
def run(
    request: Annotated[str, typer.Argument(help="One-sentence software request.")],
    yes: YesOpt = False,
    out: OutOpt = None,
    max_attempts: MaxAttemptsOpt = None,
    show_code: ShowCodeOpt = False,
    config: ConfigOpt = "config.yaml",
) -> None:
    """Turn a request into tested code."""
    settings = _load(config, max_attempts)
    session = _open_session(settings)
    ask = _approve_all if yes else ask_spec_interactive
    mode: Mode = "auto" if yes else "interactive"
    try:
        result = _with_spinner(
            lambda on_event, ask_spec: session.start(request, mode=mode, on_event=on_event,
                                                     ask_spec=ask_spec),
            ask,
        )
    except KeyboardInterrupt:
        runs = session.store.list_runs()
        raise _interrupted(runs[0]["run_id"] if runs else None) from None
    _finish(result, session, out, show_code)


@app.command()
def resume(
    run_id: Annotated[str, typer.Argument(help="Run id (a unique prefix is enough).")],
    yes: YesOpt = False,
    out: OutOpt = None,
    show_code: ShowCodeOpt = False,
    config: ConfigOpt = "config.yaml",
) -> None:
    """Continue a run that was paused at spec approval or interrupted."""
    settings = _load(config)
    session = _open_session(settings)
    full_id = session.store.find(run_id)
    if full_id is None:
        console.print(f"[red]No run matches {escape(run_id)!r}.[/]")
        raise typer.Exit(2)
    ask = _approve_all if yes else ask_spec_interactive
    try:
        result = _with_spinner(
            lambda on_event, ask_spec: session.resume(full_id, on_event=on_event,
                                                      ask_spec=ask_spec),
            ask,
        )
    except KeyboardInterrupt:
        raise _interrupted(full_id) from None
    except KeyError as exc:
        console.print(f"[red]{escape(str(exc))}[/]")
        raise typer.Exit(2) from None
    _finish(result, session, out, show_code)


# --- history / show -------------------------------------------------------------------


@app.command()
def history(
    limit: Annotated[int, typer.Option(min=1, help="How many runs to list.")] = 20,
    config: ConfigOpt = "config.yaml",
) -> None:
    """List past runs, newest first."""
    store = RunStore(_load(config).output.runs_dir)
    runs = store.list_runs()[:limit]
    if not runs:
        console.print("No runs yet.")
        return
    table = Table()
    table.add_column("Run", no_wrap=True)  # ids are copied into `show` / `resume`
    table.add_column("Created", no_wrap=True)
    for name in ("Status", "Result", "Tokens"):
        table.add_column(name)
    table.add_column("Request", ratio=1)
    for meta in runs:
        status = str(meta.get("status", ""))
        style = STATUS_STYLE.get(status, "")
        table.add_row(
            meta["run_id"],
            str(meta.get("created", ""))[:19].replace("T", " "),
            f"[{style}]{status}[/]" if style else status,
            escape(str(meta.get("label") or "")),
            str(meta.get("tokens", "")),
            escape(_shorten(str(meta.get("request", "")), 60)),
        )
    console.print(table)


@app.command()
def show(
    run_id: Annotated[str, typer.Argument(help="Run id (a unique prefix is enough).")],
    code: Annotated[bool, typer.Option("--code", help="Print the code and the tests.")] = False,
    events: Annotated[bool, typer.Option("--events", help="Print the event stream.")] = False,
    llm: Annotated[bool, typer.Option("--llm", help="List the logged LLM calls.")] = False,
    config: ConfigOpt = "config.yaml",
) -> None:
    """Details of one run."""
    store = RunStore(_load(config).output.runs_dir)
    full_id = store.find(run_id)
    meta = store.load_meta(full_id) if full_id else None
    if full_id is None or meta is None:
        console.print(f"[red]No run matches {escape(run_id)!r}.[/]")
        raise typer.Exit(2)
    table = Table(show_header=False, box=None, padding=(0, 2))
    for key in ("run_id", "created", "updated", "request", "mode", "status", "outcome_reason",
                "label", "attempts", "tokens"):
        if key in meta:
            table.add_row(key, escape(str(meta[key])))
    for role, models in (meta.get("models") or {}).items():
        table.add_row(role, ", ".join(models))
    out = store.output_dir(full_id)
    if out.is_dir():
        table.add_row("output", str(out))
        table.add_row("zip", str(store.zip_path(full_id)))
    console.print(table)
    if events:
        console.print()
        for event in store.load_events(full_id):
            render_event(event)  # type: ignore[arg-type]
    if llm:
        console.print()
        render_llm_calls(store, full_id)
    if code and out.is_dir():
        for name in ("solution.py", "test_solution.py"):
            path = out / name
            if path.is_file():
                console.print(Panel(escape(path.read_text(encoding="utf-8")), title=name,
                                    expand=False))


def render_llm_calls(store: RunStore, run_id: str) -> None:
    calls = store.load_llm_calls(run_id)
    if not calls:
        console.print("No LLM call log for this run (runs from before the log have none).")
        return
    table = Table(title=f"LLM calls ({store.llm_dir(run_id)})")
    for name in ("#", "Node", "Call", "Model", "Method", "Outcome", "Tokens", "Time",
                 "Fallbacks"):
        table.add_column(name, no_wrap=name in ("#", "Node", "Tokens", "Time"))
    for c in calls:
        outcome = str(c.get("outcome", ""))
        style = {"accepted": "green", "rejected": "yellow", "error": "red"}.get(outcome, "")
        tried = ", ".join(f"{f['model']} ({f['outcome']})" for f in c.get("fallbacks") or [])
        table.add_row(
            str(c.get("seq", "")),
            str(c.get("node", "")),
            str(c.get("call", "")),
            escape(str(c.get("model") or "-")),
            str(c.get("structured_method") or "-"),
            f"[{style}]{outcome}[/]" if style else outcome,
            str(int(c.get("input_tokens") or 0) + int(c.get("output_tokens") or 0)),
            f"{float(c.get('duration_s') or 0):.1f}s",
            escape(tried) or "-",
        )
    console.print(table)


def _shorten(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


# --- delegating commands --------------------------------------------------------------


def _delegate(main: Callable[..., int], argv: Sequence[str] | None) -> None:
    code = main(list(argv)) if argv is not None else main()
    if code:
        raise typer.Exit(code)


@sandbox_app.command("build")
def sandbox_build(config: ConfigOpt = "config.yaml") -> None:
    """Build the sandbox image (a few minutes the first time)."""
    from devteam.execution import sandbox

    _delegate(sandbox.main, ["build", "--config", config])


@sandbox_app.command("check")
def sandbox_check(config: ConfigOpt = "config.yaml") -> None:
    """Check that Docker runs and the image is up to date."""
    from devteam.execution import sandbox

    _delegate(sandbox.main, ["check", "--config", config])


@sandbox_app.command("demo", context_settings=PASSTHROUGH)
def sandbox_demo(ctx: typer.Context) -> None:
    """Run bad programs (endless loop, network, rm -rf /, ...) live in the sandbox.

    Arguments: program names (default: infinite_loop network delete_everything), --all,
    --config. See `python -m devteam sandbox demo --help`.
    """
    from devteam.execution import demo

    _delegate(demo.main, ctx.args)


@models_app.command("ping")
def models_ping() -> None:
    """Send one short request to every provider that has an API key."""
    from devteam.llm import ping

    _delegate(ping.main, None)


@models_app.command("check")
def models_check() -> None:
    """Live check of every role's model chain."""
    from devteam.llm import check

    _delegate(check.main, None)


@models_app.command("probe", context_settings=PASSTHROUGH)
def models_probe(ctx: typer.Context) -> None:
    """Structured output method per model and schema (options as in devteam.llm.probe)."""
    from devteam.llm import probe

    _delegate(probe.main, ctx.args)


@bench_app.command("tasks", context_settings=PASSTHROUGH)
def bench_tasks(ctx: typer.Context) -> None:
    """Check the benchmark tasks, e.g. `bench tasks check` (options as in devteam.bench.tasks)."""
    from devteam.bench import tasks

    _delegate(tasks.main, ctx.args)


@bench_app.command("tournament", context_settings=PASSTHROUGH)
def bench_tournament(ctx: typer.Context) -> None:
    """Model tournament (options as in devteam.bench.tournament)."""
    from devteam.bench import tournament

    _delegate(tournament.main, ctx.args)


@bench_app.command("run", context_settings=PASSTHROUGH)
def bench_run(ctx: typer.Context) -> None:
    """Benchmark run over the configurations (options as in devteam.bench.run)."""
    from devteam.bench import run as bench

    _delegate(bench.main, ctx.args)


def main() -> None:
    app()
