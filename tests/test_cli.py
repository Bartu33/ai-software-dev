"""CLI and run persistence (Phase 4, design §10.1, §11), with fake agents and sandbox."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest
from typer.testing import CliRunner

from devteam import cli
from devteam.ports import Deps
from devteam.schemas import TESTS_FILE, CodeArtifact
from devteam.session import Session
from devteam.settings import Settings, load_settings
from devteam.store import OUTPUT_FILES, RunStore, render_spec_md
from devteam.testing.fakes import (
    SOLUTION_V1,
    SOLUTION_V2,
    ScriptedAnalyst,
    ScriptedDeveloper,
    ScriptedQA,
    ScriptedSandbox,
    make_report,
    sample_spec,
    sample_test_artifact,
)

runner = CliRunner()


@pytest.fixture
def config(tmp_path: Path) -> Path:
    path = tmp_path / "config.yaml"
    path.write_text(f'output:\n  runs_dir: "{(tmp_path / "runs").as_posix()}"\n',
                    encoding="utf-8")
    return path


def fake_deps(settings: Settings, *, specs: int = 1, fail_first: bool = False) -> Deps:
    spec = sample_spec()
    reports = ([make_report(failing=[(TESTS_FILE, "test_case_1")])] if fail_first else [])
    reports.append(make_report())
    first = SOLUTION_V1 if fail_first else SOLUTION_V2
    return Deps(
        ScriptedAnalyst([spec] * specs),
        ScriptedDeveloper(CodeArtifact(code=first, notes="v1"),
                          [CodeArtifact(code=SOLUTION_V2, notes="v2")]),
        ScriptedQA(sample_test_artifact(spec)),
        ScriptedSandbox(reports),
        settings,
    )


def use_fakes(monkeypatch: pytest.MonkeyPatch, **kwargs: object) -> None:
    monkeypatch.setattr(cli, "make_deps", lambda settings: fake_deps(settings, **kwargs))


def only_run(config: Path) -> str:
    runs = RunStore(load_settings(config).output.runs_dir).list_runs()
    assert len(runs) == 1
    return str(runs[0]["run_id"])


# --- run -------------------------------------------------------------------------------


def test_run_with_yes_writes_output_and_zip(
    monkeypatch: pytest.MonkeyPatch, config: Path, tmp_path: Path
) -> None:
    use_fakes(monkeypatch, fail_first=True)
    out = tmp_path / "out"
    result = runner.invoke(cli.app, ["run", "top words", "--yes", "--out", str(out),
                                     "--config", str(config)])
    assert result.exit_code == 0, result.output
    assert "passed" in result.output and "Developer fixed the code" in result.output
    assert "✗ verify" in result.output and "✓ verify" in result.output  # failed, then passed

    store = RunStore(tmp_path / "runs")
    run_id = only_run(config)
    meta = store.load_meta(run_id)
    assert meta is not None
    assert (meta["status"], meta["mode"], meta["attempts"]) == ("passed", "auto", 1)
    assert meta["label"] == "examples ✓, 5/5 tests passed"

    output = store.output_dir(run_id)
    assert sorted(p.name for p in output.iterdir()) == sorted(OUTPUT_FILES)
    assert (output / "solution.py").read_text(encoding="utf-8") == SOLUTION_V2
    report = json.loads((output / "report.json").read_text(encoding="utf-8"))
    assert report["status"] == "passed" and report["verification"]["passed"] == 8
    assert (output / "SPEC.md").read_text(encoding="utf-8").startswith("# Most frequent words")
    with zipfile.ZipFile(store.zip_path(run_id)) as zf:
        assert sorted(zf.namelist()) == sorted(OUTPUT_FILES)
    assert sorted(p.name for p in out.iterdir()) == sorted(OUTPUT_FILES)

    events = store.load_events(run_id)
    assert events[0]["node"] == "analyst" and events[-1]["node"] == "finalize"


def test_failed_run_exits_with_1(monkeypatch: pytest.MonkeyPatch, config: Path) -> None:
    def deps(settings: Settings) -> Deps:
        failing = make_report(failing=[(TESTS_FILE, "test_case_1")])
        return Deps(ScriptedAnalyst([sample_spec()]),
                    ScriptedDeveloper(CodeArtifact(code=SOLUTION_V1, notes="v1"),
                                      [CodeArtifact(code=SOLUTION_V1, notes="same")]),
                    ScriptedQA(sample_test_artifact()),
                    ScriptedSandbox([failing, failing]), settings)

    monkeypatch.setattr(cli, "make_deps", deps)
    result = runner.invoke(cli.app, ["run", "x", "--yes", "--config", str(config)])
    assert result.exit_code == 1
    assert "stagnation" in result.output


def test_max_attempts_option(monkeypatch: pytest.MonkeyPatch, config: Path) -> None:
    seen: list[int] = []

    def deps(settings: Settings) -> Deps:
        seen.append(settings.workflow.max_attempts)
        return fake_deps(settings)

    monkeypatch.setattr(cli, "make_deps", deps)
    result = runner.invoke(cli.app, ["run", "x", "--yes", "--max-attempts", "5",
                                     "--config", str(config)])
    assert result.exit_code == 0, result.output
    assert seen == [5]


# --- spec approval ----------------------------------------------------------------------


def test_interactive_approval(monkeypatch: pytest.MonkeyPatch, config: Path) -> None:
    use_fakes(monkeypatch)
    result = runner.invoke(cli.app, ["run", "top words", "--config", str(config)], input="a\n")
    assert result.exit_code == 0, result.output
    assert "Specification: Most frequent words" in result.output
    assert "top_words('a b a', 1)" in result.output  # examples table
    meta = RunStore(load_settings(config).output.runs_dir).load_meta(only_run(config))
    assert meta is not None and meta["status"] == "passed" and meta["mode"] == "interactive"


def test_revise_then_approve(monkeypatch: pytest.MonkeyPatch, config: Path) -> None:
    use_fakes(monkeypatch, specs=2)
    result = runner.invoke(cli.app, ["run", "top words", "--config", str(config)],
                           input="r\nignore punctuation\na\n")
    assert result.exit_code == 0, result.output
    assert "(revision 1)" in result.output
    assert "User requested changes" in result.output


def test_quit_at_approval_then_resume(monkeypatch: pytest.MonkeyPatch, config: Path) -> None:
    use_fakes(monkeypatch)
    first = runner.invoke(cli.app, ["run", "top words", "--config", str(config)], input="q\n")
    assert first.exit_code == 0, first.output
    assert "waiting_for_approval" in first.output and "devteam resume" in first.output
    run_id = only_run(config)
    store = RunStore(load_settings(config).output.runs_dir)
    meta = store.load_meta(run_id)
    assert meta is not None and meta["status"] == "waiting_for_approval"

    # A new process: new session, new graph, same checkpoint file. A prefix is enough.
    second = runner.invoke(cli.app, ["resume", run_id[:6], "--config", str(config)],
                           input="a\n")
    assert second.exit_code == 0, second.output
    assert "Specification:" in second.output and "passed" in second.output
    meta = store.load_meta(run_id)
    assert meta is not None and meta["status"] == "passed"
    assert store.output_dir(run_id).is_dir()

    again = runner.invoke(cli.app, ["resume", run_id, "--config", str(config)])
    assert again.exit_code == 0 and "passed" in again.output  # finished: shown as it is


def test_resume_unknown_run(monkeypatch: pytest.MonkeyPatch, config: Path) -> None:
    use_fakes(monkeypatch)
    result = runner.invoke(cli.app, ["resume", "nope", "--config", str(config)])
    assert result.exit_code == 2 and "No run matches" in result.output


# --- history / show ---------------------------------------------------------------------


def test_history_and_show(monkeypatch: pytest.MonkeyPatch, config: Path) -> None:
    empty = runner.invoke(cli.app, ["history", "--config", str(config)])
    assert "No runs yet" in empty.output

    use_fakes(monkeypatch)
    runner.invoke(cli.app, ["run", "top words please", "--yes", "--config", str(config)])
    run_id = only_run(config)

    listed = runner.invoke(cli.app, ["history", "--config", str(config)],
                           env={"COLUMNS": "160"})
    assert listed.exit_code == 0
    assert run_id in listed.output and "top words please" in listed.output
    narrow = runner.invoke(cli.app, ["history", "--config", str(config)], env={"COLUMNS": "60"})
    assert run_id in narrow.output  # the id never wraps, even in a narrow terminal

    shown = runner.invoke(cli.app, ["show", run_id, "--code", "--events",
                                    "--config", str(config)])
    assert shown.exit_code == 0, shown.output
    assert "outcome_reason" in shown.output and "all_passed" in shown.output
    assert "def top_words" in shown.output  # --code
    assert "Spec approval skipped" in shown.output  # --events

    missing = runner.invoke(cli.app, ["show", "zzz", "--config", str(config)])
    assert missing.exit_code == 2


# --- store --------------------------------------------------------------------------------


def test_spec_markdown() -> None:
    md = render_spec_md(sample_spec())
    assert md.startswith("# Most frequent words\n")
    assert "def top_words(text: str, k: int = 5) -> list[tuple[str, int]]" in md
    assert "| `top_words('x', -1)` | raises `ValueError` |" in md
    assert "## Assumptions" in md


def test_find_by_prefix(tmp_path: Path) -> None:
    store = RunStore(tmp_path)
    store.save_meta("abc123", request="a")
    store.save_meta("abd456", request="b")
    assert store.find("abc") == "abc123"
    assert store.find("ab") is None  # ambiguous
    assert store.find("zz") is None


def test_session_resume_in_a_new_session(tmp_path: Path) -> None:
    settings = Settings.model_validate({"output": {"runs_dir": str(tmp_path / "runs")}})
    paused = Session(fake_deps(settings), settings).start(
        "x", mode="interactive", on_event=lambda e: None, ask_spec=lambda p: None)
    assert paused.outcome == "paused"

    events: list[str] = []
    done = Session(fake_deps(settings), settings).resume(
        paused.run_id, on_event=lambda e: events.append(e["node"]),
        ask_spec=lambda p: {"approved": True})
    assert (done.outcome, done.status) == ("finished", "passed")
    assert events[0] == "spec_review" and events[-1] == "finalize"
    assert done.state["examples_trusted"] is True


def test_delegating_commands(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []
    from devteam.bench import tasks
    from devteam.execution import demo, sandbox

    monkeypatch.setattr(sandbox, "main", lambda argv: calls.append(argv) or 0)
    monkeypatch.setattr(tasks, "main", lambda argv: calls.append(argv) or 3)
    monkeypatch.setattr(demo, "main", lambda argv: calls.append(argv) or 0)
    assert runner.invoke(cli.app, ["sandbox", "check"]).exit_code == 0
    result = runner.invoke(cli.app, ["bench", "tasks", "check", "001", "--tasks-dir", "x"])
    assert result.exit_code == 3
    assert runner.invoke(cli.app, ["sandbox", "demo", "network", "--all"]).exit_code == 0
    assert calls == [["check", "--config", "config.yaml"],
                     ["check", "001", "--tasks-dir", "x"],
                     ["network", "--all"]]


def test_approval_prompt_shows_the_keys_and_ignores_case(
    monkeypatch: pytest.MonkeyPatch, config: Path
) -> None:
    use_fakes(monkeypatch)
    result = runner.invoke(cli.app, ["run", "x", "--config", str(config)], input="A\n",
                           env={"COLUMNS": "160"})
    assert result.exit_code == 0, result.output
    assert "[a]pprove / [r]evise / [q]uit" in result.output
    assert "Please select one of the available options" not in result.output


def test_unusable_sandbox_gives_a_short_message(
    monkeypatch: pytest.MonkeyPatch, config: Path
) -> None:
    from devteam.execution.sandbox import SandboxUnavailable

    def no_docker(settings: Settings) -> Deps:
        raise SandboxUnavailable("Cannot reach Docker. Start Docker Desktop and try again.")

    monkeypatch.setattr(cli, "make_deps", no_docker)
    for args in (["run", "x", "--yes"], ["resume", "abc"]):
        result = runner.invoke(cli.app, [*args, "--config", str(config)])
        assert result.exit_code == 2
        assert "Start Docker Desktop" in result.output
        assert "Traceback" not in result.output
