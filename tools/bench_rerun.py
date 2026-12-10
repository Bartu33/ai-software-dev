"""Phase 7 partial benchmark re-run: B0, B1 and F on all 20 tasks, 3 repetitions (180 runs).

    python tools/bench_rerun.py --dry-run     # print the plan, start nothing
    python tools/bench_rerun.py               # run it, then write the report

It repeats the Phase 6b setup (design §15.6) with the current system: every Groq key gets
its own process, its own daily quota file, its own CSV and a share of the tasks; Gemini's
15 requests/min are split between the processes. The keys are read from the environment
or `.env` as GROQ_API_KEY_1, GROQ_API_KEY_2, ... (GROQ_API_KEY alone means one process).
The script never prints a key.

The runs need about 660K tokens (6b averages: B0 1.2K, B1 2.9K, F 6.9K per run). One Groq
key allows 200K tokens/day; past 90% the Developer falls back to DeepSeek for the rest of
the day (paid, a few cents), which mixes two Developer models in the results. Five keys
keep every process under the limit, as in 6b.

Everything goes to `runs/rerun/` (configs, quota files, CSVs, logs). Starting the script
again continues where it stopped: `bench run` skips the rows its CSV already has. At the
end `tools/bench_report.py` writes `benchmark/results/rerun/` (bench.csv, summary.md,
bench_chart.png); the Phase 6b files in `benchmark/results/` are not touched.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
TASKS_DIR = ROOT / "benchmark" / "tasks"
WORK_DIR = ROOT / "runs" / "rerun"
REPORT_DIR = ROOT / "benchmark" / "results" / "rerun"
CONFIGS = ("B0", "B1", "F")
GEMINI = "google_genai:gemini-3.5-flash-lite"
GEMINI_RPM = 15  # free tier, shared by every process (one Gemini key)
TOKENS_PER_RUN = {"B0": 1_200, "B1": 2_900, "F": 6_900, "F-noex": 7_900, "F-see": 9_400}
GROQ_TPD = 200_000


@dataclass(frozen=True)
class Process:
    number: int
    tasks: list[str]
    config: Path
    csv: Path
    log: Path

    def tokens(self, configs: tuple[str, ...], reps: int) -> int:
        return len(self.tasks) * reps * sum(TOKENS_PER_RUN[c] for c in configs)


def read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        name, sep, value = line.strip().partition("=")
        if sep and not name.startswith("#"):
            values[name.strip()] = value.strip().strip('"').strip("'")
    return values


def groq_keys(env: dict[str, str]) -> list[str]:
    """GROQ_API_KEY_1, _2, ... in order; GROQ_API_KEY alone if there are none."""
    numbered = []
    i = 1
    while env.get(f"GROQ_API_KEY_{i}"):
        numbered.append(env[f"GROQ_API_KEY_{i}"])
        i += 1
    if numbered:
        return numbered
    return [env["GROQ_API_KEY"]] if env.get("GROQ_API_KEY") else []


def task_ids(tasks_dir: Path) -> list[str]:
    return sorted(p.name.split("_", 1)[0] for p in tasks_dir.iterdir()
                  if p.is_dir() and (p / "task.yaml").is_file())


def split(tasks: list[str], n: int) -> list[list[str]]:
    """Round robin, so easy and hard tasks spread over the processes."""
    return [tasks[i::n] for i in range(n) if tasks[i::n]]


def process_config(base: dict[str, Any], number: int, n: int, work: Path) -> dict[str, Any]:
    config: dict[str, Any] = yaml.safe_load(yaml.safe_dump(base))  # deep copy
    config.setdefault("llm", {})["quota_db"] = (work / f"quota_{number}.sqlite").as_posix()
    limits = config.setdefault("rate_limits", {})
    limits[GEMINI] = {**limits.get(GEMINI, {}), "rpm": max(1, GEMINI_RPM // n)}
    return config


def plan(tasks: list[str], n: int, base: dict[str, Any], work: Path) -> list[Process]:
    processes = []
    for i, group in enumerate(split(tasks, n), start=1):
        config = work / f"config_{i}.yaml"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(yaml.safe_dump(process_config(base, i, n, work), sort_keys=False),
                          encoding="utf-8")
        processes.append(Process(i, group, config, work / f"bench_{i}.csv", work / f"log_{i}.txt"))
    return processes


def command(p: Process, configs: tuple[str, ...], reps: int) -> list[str]:
    return [sys.executable, "-m", "devteam.bench.run", "--configs", *configs,
            "--tasks", *p.tasks, "--reps", str(reps), "--out", str(p.csv),
            "--config", str(p.config)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python tools/bench_rerun.py")
    parser.add_argument("--configs", nargs="+", default=list(CONFIGS))
    parser.add_argument("--reps", type=int, default=3)
    parser.add_argument("--dry-run", action="store_true", help="print the plan only")
    args = parser.parse_args(argv)
    configs = tuple(args.configs)

    env = {**read_env_file(ROOT / ".env"), **{k: v for k, v in os.environ.items() if v}}
    keys = groq_keys(env)
    if not keys:
        print("Error: no Groq key (GROQ_API_KEY_1, ... or GROQ_API_KEY in .env)",
              file=sys.stderr)
        return 1
    base = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    processes = plan(task_ids(TASKS_DIR), len(keys), base, WORK_DIR)

    total = 0
    for p in processes:
        tokens = p.tokens(configs, args.reps)
        total += tokens
        over = tokens > 0.9 * GROQ_TPD
        warn = "  (over 90% of the Groq day: DeepSeek takes over)" if over else ""
        print(f"process {p.number}: Groq key {p.number}, tasks {' '.join(p.tasks)}, "
              f"~{tokens // 1000}K tokens{warn}")
    runs = sum(len(p.tasks) for p in processes) * len(configs) * args.reps
    print(f"{runs} runs, ~{total // 1000}K tokens; Gemini {max(1, GEMINI_RPM // len(keys))} "
          f"requests/min per process; logs in {WORK_DIR}")
    if args.dry_run:
        return 0

    started = []
    for p, key in zip(processes, keys, strict=False):
        log = p.log.open("a", encoding="utf-8")
        child_env = {**os.environ, "GROQ_API_KEY": key, "PYTHONIOENCODING": "utf-8"}
        started.append((p, log, subprocess.Popen(command(p, configs, args.reps), cwd=ROOT,
                                                 env=child_env, stdout=log,
                                                 stderr=subprocess.STDOUT)))
    failed = 0
    for p, log, proc in started:
        code = proc.wait()
        log.close()
        print(f"process {p.number} finished with exit code {code} (log: {p.log})")
        failed += code != 0
    if failed:
        print("Some processes stopped early. Start the script again to continue; finished "
              "rows are kept.", file=sys.stderr)

    csvs = [str(p.csv) for p in processes if p.csv.is_file()]
    if csvs:
        report = subprocess.run([sys.executable, str(ROOT / "tools" / "bench_report.py"),
                                 *csvs, "--out", str(REPORT_DIR), "--title", "Phase 7 re-run"],
                                cwd=ROOT, check=False)
        if report.returncode != 0:
            print(f"The report failed (exit code {report.returncode}); the runs are kept. "
                  "Fix the error, then start the script again.", file=sys.stderr)
            return 2
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
