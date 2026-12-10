"""`tools/bench_rerun.py`: the plan of the Phase 7 re-run (no process is started)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def rerun() -> ModuleType:
    spec = importlib.util.spec_from_file_location("bench_rerun", ROOT / "tools" / "bench_rerun.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["bench_rerun"] = module  # dataclasses look their module up
    spec.loader.exec_module(module)
    return module


def test_numbered_keys_win_over_the_single_key(rerun: ModuleType) -> None:
    env = {"GROQ_API_KEY": "k", "GROQ_API_KEY_1": "a", "GROQ_API_KEY_2": "b",
           "GROQ_API_KEY_4": "not reached: 3 is missing"}
    assert rerun.groq_keys(env) == ["a", "b"]
    assert rerun.groq_keys({"GROQ_API_KEY": "k"}) == ["k"]
    assert rerun.groq_keys({"GROQ_API_KEY": ""}) == []


def test_env_file_is_read_without_comments_or_quotes(rerun: ModuleType, tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text('# comment\nGROQ_API_KEY_1="a"\nGOOGLE_API_KEY=\nX = y\n', encoding="utf-8")
    assert rerun.read_env_file(env) == {"GROQ_API_KEY_1": "a", "GOOGLE_API_KEY": "", "X": "y"}
    assert rerun.read_env_file(tmp_path / "missing") == {}


def test_tasks_are_split_round_robin(rerun: ModuleType) -> None:
    tasks = [f"{i:03d}" for i in range(1, 21)]
    groups = rerun.split(tasks, 5)
    assert groups[0] == ["001", "006", "011", "016"]
    assert sorted(t for g in groups for t in g) == tasks
    assert rerun.split(tasks[:2], 5) == [["001"], ["002"]]  # no empty process


def test_every_process_gets_its_own_quota_file_and_a_share_of_gemini(
    rerun: ModuleType, tmp_path: Path
) -> None:
    base = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    processes = rerun.plan(rerun.task_ids(ROOT / "benchmark" / "tasks"), 5, base, tmp_path)
    assert [len(p.tasks) for p in processes] == [4, 4, 4, 4, 4]
    configs = [yaml.safe_load(p.config.read_text(encoding="utf-8")) for p in processes]
    assert len({c["llm"]["quota_db"] for c in configs}) == 5
    assert all(c["rate_limits"][rerun.GEMINI]["rpm"] == 3 for c in configs)
    assert all(c["rate_limits"][rerun.GEMINI]["rpd"] == 500 for c in configs)  # kept
    assert configs[0]["models"] == base["models"]  # the system under test is unchanged
    assert base["llm"]["quota_db"] == "runs/quota.sqlite"  # the base config is not changed
    cmd = rerun.command(processes[0], ("B0", "B1", "F"), 3)
    assert cmd[1:] == ["-m", "devteam.bench.run", "--configs", "B0", "B1", "F", "--tasks",
                       "001", "006", "011", "016", "--reps", "3", "--out",
                       str(processes[0].csv), "--config", str(processes[0].config)]
    assert processes[0].tokens(("B0", "B1", "F"), 3) == 4 * 3 * 11_000
