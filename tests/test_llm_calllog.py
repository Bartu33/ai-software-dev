"""LLM call log in runs/<run_id>/llm/ (design §11): records, numbering, secrets, CLI."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from devteam import cli
from devteam.agents.wiring import build_deps
from devteam.llm.calllog import MASK, CallLog, redact, secret_values
from devteam.llm.factory import AllModelsFailed
from devteam.llm.runs import run_scope
from devteam.schemas import CodeArtifact
from devteam.store import RunStore
from devteam.testing.fakes import SOLUTION_V1, ScriptedSandbox, sample_spec
from tests.agent_fakes import Team, api_keys, bad, ok, raw

SPEC = sample_spec()
CODE = CodeArtifact(code=SOLUTION_V1, notes="first draft")
SECRETS = ("test-groq-key", "test-deepseek-key", "test-nvidia-key")


def logged_team(tmp_path: Path, **scripts: list[Any]) -> tuple[Team, RunStore]:
    team = Team(None, **scripts)
    store = RunStore(tmp_path / "runs")
    calls = CallLog(store, secret_values(api_keys()))
    for agent in (team.analyst, team.developer, team.qa):
        agent.calls = calls
    return team, store


def all_log_text(store: RunStore, run_id: str) -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in store.llm_dir(run_id).iterdir())


# --- store -----------------------------------------------------------------------------


def test_calls_are_numbered_in_order_and_read_back(tmp_path: Path) -> None:
    store = RunStore(tmp_path)
    assert store.load_llm_calls("r1") == []  # runs from before the log
    first = store.write_llm_call("r1", {"node": "analyst"})
    second = store.write_llm_call("r1", {"node": "developer_write"})
    assert (first.name, second.name) == ("001-analyst.json", "002-developer_write.json")
    assert [c["seq"] for c in store.load_llm_calls("r1")] == [1, 2]
    (store.llm_dir("r1") / "notes.txt").write_text("ignored", encoding="utf-8")
    assert len(store.load_llm_calls("r1")) == 2


def test_parallel_writers_get_unique_numbers(tmp_path: Path) -> None:
    store = RunStore(tmp_path)
    threads = [threading.Thread(target=store.write_llm_call, args=("r1", {"node": f"n{i}"}))
               for i in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(c["seq"] for c in store.load_llm_calls("r1")) == list(range(1, 21))


# --- records from the agents -------------------------------------------------------------


def test_rejected_answer_and_repair_are_two_records(tmp_path: Path) -> None:
    team, store = logged_team(tmp_path, developer=[bad(), ok(CODE, tokens=(400, 300))])
    with run_scope("run-1", attempt=0):
        team.developer.write(SPEC)

    first, repair = store.load_llm_calls("run-1")
    assert (first["seq"], first["node"], first["role"], first["call"]) == (
        1, "developer_write", "developer", "first")
    assert first["outcome"] == "rejected" and "does not match the schema" in first["problems"]
    assert first["response"]["content"] == "{not json" and first["parsed"] is None
    assert first["model"] == "deepseek:dev-model" and first["provider"] == "deepseek"
    assert first["structured_method"] == "json_schema" and first["schema"] == "CodeArtifact"
    assert [m["role"] for m in first["messages"]] == ["system", "user"]
    assert "top_words" in first["messages"][1]["content"]

    assert repair["call"] == "repair" and repair["outcome"] == "accepted"
    assert repair["messages"][-1]["role"] == "user"
    assert "previous answer was rejected" in repair["messages"][-1]["content"]
    assert repair["parsed"]["code"] == SOLUTION_V1 and repair["problems"] is None
    assert (repair["input_tokens"], repair["output_tokens"]) == (400, 300)
    assert repair["duration_s"] >= 0 and repair["latency_s"] is not None
    assert repair["fallbacks"] == []


def test_fix_call_records_its_node_and_round(tmp_path: Path) -> None:
    team, store = logged_team(tmp_path, analyst=[ok(SPEC)])
    with run_scope("run-2", attempt=2):
        team.analyst.analyze("top words", feedback=None, previous=None, forced_signature=None)
    (call,) = store.load_llm_calls("run-2")
    assert (call["node"], call["attempt"]) == ("analyst", 2)
    assert team.developer.node_name(True) == "developer_fix"
    assert team.qa.node_name(False) == "qa_write"


def test_no_model_answering_is_logged_with_the_fallbacks(tmp_path: Path) -> None:
    error = ValueError("400 bad request")
    error.status_code = 400  # type: ignore[attr-defined]
    team, store = logged_team(tmp_path, developer=[error])
    with run_scope("run-3"), pytest.raises(AllModelsFailed):
        team.developer.write(SPEC)
    (call,) = store.load_llm_calls("run-3")
    assert call["outcome"] == "error" and call["model"] is None
    assert call["error"].startswith("AllModelsFailed:")
    assert call["fallbacks"][0]["model"] == "deepseek:dev-model"
    assert call["fallbacks"][0]["outcome"] == "failed"


def test_a_failing_log_never_stops_the_run(tmp_path: Path) -> None:
    team, store = logged_team(tmp_path, developer=[ok(CODE)])
    store.root = tmp_path / "file"
    store.root.write_text("not a folder", encoding="utf-8")  # every write fails
    with run_scope("run-4"):
        assert team.developer.write(SPEC).output == CODE


def test_build_deps_gives_every_agent_the_call_log(tmp_path: Path) -> None:
    team = Team()
    deps = build_deps(team.settings, api_keys(), factory=team.factory,
                      sandbox=ScriptedSandbox([]))
    assert deps.analyst.calls is not None  # type: ignore[attr-defined]
    assert deps.developer.calls is deps.qa.calls  # type: ignore[attr-defined]


# --- secrets -----------------------------------------------------------------------------


def test_api_keys_never_reach_the_log(tmp_path: Path) -> None:
    leaky = (f"key {SECRETS[1]} and gsk_{'a' * 30} and nvapi-{'B' * 40} "
             f"AIza{'c' * 35}")
    answer = {"raw": raw(leaky), "parsed": CODE, "parsing_error": None}
    error = ValueError(f"400 bad request (api_key={SECRETS[1]})")
    error.status_code = 400  # type: ignore[attr-defined]
    team, store = logged_team(tmp_path, developer=[answer], qa=[error])
    with run_scope("run-5"):
        team.developer.write(SPEC)
        with pytest.raises(AllModelsFailed):
            team.qa.write(SPEC)

    text = all_log_text(store, "run-5")
    assert MASK in text
    for secret in (*SECRETS, "gsk_aaaa", "nvapi-BBBB", "AIzaccc"):
        assert secret not in text
    calls = store.load_llm_calls("run-5")
    assert len(calls) == 2 and all("headers" not in json.dumps(c) for c in calls)


def test_redact_masks_longer_keys_first_and_skips_short_values() -> None:
    assert redact("x secret-key-long y", ["secret-key", "secret-key-long"]) == "x *** y"
    assert set(secret_values(api_keys())) == set(SECRETS)


# --- CLI ---------------------------------------------------------------------------------


def test_show_llm_lists_the_calls(tmp_path: Path) -> None:
    config = tmp_path / "config.yaml"
    runs = tmp_path / "runs"
    config.write_text(f'output:\n  runs_dir: "{runs.as_posix()}"\n', encoding="utf-8")
    store = RunStore(runs)
    store.save_meta("abc123", request="top words", status="passed")
    runner = CliRunner()

    none = runner.invoke(cli.app, ["show", "abc123", "--llm", "--config", str(config)])
    assert none.exit_code == 0 and "No LLM call log" in none.output

    store.write_llm_call("abc123", {
        "node": "developer_fix", "call": "repair", "model": "deepseek:deepseek-flash",
        "structured_method": "json_mode", "outcome": "accepted", "input_tokens": 1200,
        "output_tokens": 300, "duration_s": 12.34,
        "fallbacks": [{"model": "groq:x", "outcome": "failed", "reason": "429"}]})
    shown = runner.invoke(cli.app, ["show", "abc123", "--llm", "--config", str(config)],
                          env={"COLUMNS": "200"})
    assert shown.exit_code == 0, shown.output
    for text in ("developer_fix", "repair", "deepseek:deepseek-flash", "json_mode",
                 "accepted", "1500", "12.3s", "groq:x (failed)"):
        assert text in shown.output


def test_content_blocks_are_logged_as_text(tmp_path: Path) -> None:
    blocks = [{"type": "text", "text": "{\"code\": "}, {"type": "text", "text": "\"x\"}"}]
    answer = {"raw": raw(blocks), "parsed": CODE, "parsing_error": None}  # type: ignore[arg-type]
    team, store = logged_team(tmp_path, developer=[answer])
    with run_scope("run-6"):
        team.developer.write(SPEC)
    assert store.load_llm_calls("run-6")[0]["response"]["content"] == '{"code": "x"}'
