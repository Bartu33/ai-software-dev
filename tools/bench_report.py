"""Benchmark report: merge the CSVs, print the tables, draw the chart (design §15.3-§15.5).

    python tools/bench_report.py benchmark/results/bench.csv benchmark/results/bench_2.csv ...
    python tools/bench_report.py runs/rerun/bench_*.csv --out benchmark/results/rerun \
        --title "Phase 7 re-run"

Writes the merged rows to `<out>/bench.csv`, `<out>/summary.md` and `<out>/bench_chart.png`
(default `benchmark/results`, the Phase 6b run). Rows are deduplicated by (config, task,
rep); the first file wins.
"""

from __future__ import annotations

import argparse
import csv
import math
import statistics
from collections import defaultdict
from pathlib import Path

ORDER = ["B0", "B1", "F-noex", "F-see", "F"]
OUT = Path("benchmark/results")


def read(paths: list[str]) -> list[dict[str, str]]:
    seen: set[tuple[str, str, str]] = set()
    rows: list[dict[str, str]] = []
    for p in paths:
        with open(p, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                key = (r["config"], r["task"], r["rep"])
                if key not in seen:
                    seen.add(key)
                    rows.append(r)
    return rows


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return 0.0, 0.0
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    # Clamp so the interval always contains p: float rounding can put the upper
    # bound a hair below 1.0 when k == n, which gives matplotlib a negative error bar.
    return max(0.0, min(p, c - h)), min(1.0, max(p, c + h))


def sign_test(wins: int, losses: int) -> float:
    n = wins + losses
    if n == 0:
        return 1.0
    k = min(wins, losses)
    p: float = sum(math.comb(n, i) for i in range(k + 1)) / 2**n
    return min(1.0, 2 * p)


def full(r: dict[str, str]) -> float:
    return float(float(r["hidden_rate"]) == 1.0)


def main(paths: list[str], out: Path = OUT, title: str = "Phase 6b") -> None:
    rows = read(paths)
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "bench.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(sorted(rows, key=lambda r: (r["config"], r["task"], int(r["rep"]))))

    configs = [c for c in ORDER if any(r["config"] == c for r in rows)]
    tasks = sorted({r["task"] for r in rows})
    by = defaultdict(list)
    for r in rows:
        by[(r["config"], r["task"])].append(r)

    lines = [f"# {title} benchmark results", ""]
    lines += ["## Summary per configuration", "",
              "| Config | Runs | Reps | Aborted | Hidden pass (all tests) | 95% CI "
              "| Mean ± std over reps | Hidden tests passed | Own pass | Self-deception "
              "| Fix rounds | Tokens / run | Time / run |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    chart = []
    for c in configs:
        mine = [r for r in rows if r["config"] == c]
        n = len(mine)
        k = int(sum(full(r) for r in mine))
        lo, hi = wilson(k, n)
        reps = sorted({int(r["rep"]) for r in mine})
        per_rep = [statistics.fmean(full(r) for r in mine if int(r["rep"]) == rep) for rep in reps]
        sd = statistics.stdev(per_rep) if len(per_rep) > 1 else float("nan")
        judged = [r for r in mine if r["own_passed"] in ("0", "1")]
        claimed = [r for r in judged if r["own_passed"] == "1"]
        own = f"{len(claimed) / len(judged):.0%}" if judged else "-"
        sdec = (f"{sum(float(r['hidden_rate']) < 1 for r in claimed) / len(claimed):.0%}"
                if claimed else "-")
        sd_text = f"{statistics.fmean(per_rep):.0%} ± {sd:.0%}" if len(per_rep) > 1 else "- (1 rep)"
        lines.append(
            f"| {c} | {n} | {len(reps)} | {sum(r['status'] == 'aborted' for r in mine)} "
            f"| {k / n:.0%} | {lo:.0%}-{hi:.0%} | {sd_text} "
            f"| {statistics.fmean(float(r['hidden_rate']) for r in mine):.1%} | {own} | {sdec} "
            f"| {statistics.fmean(float(r['fix_rounds']) for r in mine):.2f} "
            f"| {statistics.fmean(float(r['tokens']) for r in mine):,.0f} "
            f"| {statistics.fmean(float(r['duration_s']) for r in mine):.0f} s |")
        chart.append((c, k / n, lo, hi, statistics.fmean(float(r["hidden_rate"]) for r in mine)))

    lines += ["", "## Per task: runs passing every hidden test (k / runs)", "",
              "| Task | Difficulty | " + " | ".join(configs) + " |",
              "|---|---|" + "---|" * len(configs)]
    diff = {r["task"]: r["difficulty"] for r in rows}
    for t in tasks:
        cells = []
        for c in configs:
            rs = by.get((c, t), [])
            cells.append(f"{int(sum(full(r) for r in rs))}/{len(rs)}" if rs else "-")
        lines.append(f"| {t} | {diff[t]} | " + " | ".join(cells) + " |")

    lines += ["", "## Pairwise comparison "
              "(per task, mean hidden-test share over its reps; sign test)", "",
              "| A vs B | A better | B better | Ties | Two-sided p |", "|---|---|---|---|---|"]
    for a, b in [("F", "F-see"), ("F", "B0"), ("F", "B1"), ("B1", "B0"), ("F", "F-noex")]:
        if a not in configs or b not in configs:
            continue
        wins = losses = ties = 0
        for t in tasks:
            ra, rb = by.get((a, t)), by.get((b, t))
            if not ra or not rb:
                continue
            ma = statistics.fmean(float(r["hidden_rate"]) for r in ra)
            mb = statistics.fmean(float(r["hidden_rate"]) for r in rb)
            if abs(ma - mb) < 1e-9:
                ties += 1
            elif ma > mb:
                wins += 1
            else:
                losses += 1
        lines.append(f"| {a} vs {b} | {wins} | {losses} | {ties} | {sign_test(wins, losses):.3f} |")

    lines += ["", "## Failure types (runs that did not pass every hidden test)", "",
              "| Config | Status / reason | Count |", "|---|---|---|"]
    for c in configs:
        cnt: dict[str, int] = defaultdict(int)
        for r in rows:
            if r["config"] == c and full(r) < 1:
                cnt[f"{r['status']} / {r['outcome_reason'] or '-'}"] += 1
        for k2, v in sorted(cnt.items(), key=lambda kv: -kv[1]):
            lines.append(f"| {c} | {k2} | {v} |")
    contested = sum(int(r["contested"] or 0) for r in rows)
    lines += ["", f"Contested tests over all runs: {contested}.", "",
              "With 20 tasks the statistical power is limited (design §15.3); "
              "the CI column is a Wilson 95% interval over all runs of a configuration."]
    (out / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    names = [c[0] for c in chart]
    vals = [c[1] * 100 for c in chart]
    err = [[(c[1] - c[2]) * 100 for c in chart], [(c[3] - c[1]) * 100 for c in chart]]
    tests = [c[4] * 100 for c in chart]
    x = range(len(names))
    fig, ax = plt.subplots(figsize=(8, 4.5))
    bars = ax.bar([i - 0.2 for i in x], vals, 0.4, yerr=err, capsize=5, color="#3b6ea5",
                  label="Runs passing every hidden test (95% CI)")
    ax.bar([i + 0.2 for i in x], tests, 0.4, color="#9cc3e6", label="Share of hidden tests passed")
    for bar, value in zip(bars, vals, strict=True):
        ax.text(bar.get_x() + bar.get_width() / 2, 2, f"{value:.0f}%",
                ha="center", color="white", fontsize=9)
    ax.set_xticks(list(x), names)
    ax.set_ylim(0, 105)
    ax.set_ylabel("%")
    ax.set_title(f"{title}: hidden-test success per configuration")
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.08), ncol=2, fontsize=8, frameon=False)
    fig.tight_layout()
    fig.savefig(out / "bench_chart.png", dpi=150)
    print(f"\nwrote {out / 'bench.csv'}, {out / 'summary.md'}, {out / 'bench_chart.png'}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog="python tools/bench_report.py")
    parser.add_argument("csv", nargs="*", help=f"result CSVs (default: {OUT / 'bench.csv'})")
    parser.add_argument("--out", type=Path, default=OUT, help="folder for the three outputs")
    parser.add_argument("--title", default="Phase 6b", help="heading of the summary and chart")
    args = parser.parse_args()
    main(args.csv or [str(OUT / "bench.csv")], args.out, args.title)
