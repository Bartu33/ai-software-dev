# Phase 7 re-run benchmark results

## Summary per configuration

| Config | Runs | Reps | Aborted | Hidden pass (all tests) | 95% CI | Mean ± std over reps | Hidden tests passed | Own pass | Self-deception | Fix rounds | Tokens / run | Time / run |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| B0 | 60 | 3 | 0 | 98% | 91%-100% | 98% ± 3% | 99.9% | - | - | 0.00 | 1,593 | 11 s |
| B1 | 60 | 3 | 0 | 100% | 94%-100% | 100% ± 0% | 100.0% | 98% | 0% | 0.22 | 5,666 | 34 s |
| F | 60 | 3 | 0 | 100% | 94%-100% | 100% ± 0% | 100.0% | 100% | 0% | 0.05 | 6,922 | 32 s |

## Per task: runs passing every hidden test (k / runs)

| Task | Difficulty | B0 | B1 | F |
|---|---|---|---|---|
| 001_top_words | easy | 3/3 | 3/3 | 3/3 |
| 002_is_palindrome | easy | 3/3 | 3/3 | 3/3 |
| 003_roman_to_int | medium | 2/3 | 3/3 | 3/3 |
| 004_merge_intervals | medium | 3/3 | 3/3 | 3/3 |
| 005_shortest_path | hard | 3/3 | 3/3 | 3/3 |
| 006_min_meeting_rooms | hard | 3/3 | 3/3 | 3/3 |
| 007_chunk | easy | 3/3 | 3/3 | 3/3 |
| 008_dedupe | easy | 3/3 | 3/3 | 3/3 |
| 009_binary_to_int | easy | 3/3 | 3/3 | 3/3 |
| 010_run_length_encode | easy | 3/3 | 3/3 | 3/3 |
| 011_second_largest | easy | 3/3 | 3/3 | 3/3 |
| 012_eval_expression | medium | 3/3 | 3/3 | 3/3 |
| 013_parse_duration | medium | 3/3 | 3/3 | 3/3 |
| 014_summarize_ranges | medium | 3/3 | 3/3 | 3/3 |
| 015_spiral_order | medium | 3/3 | 3/3 | 3/3 |
| 016_wrap_text | medium | 3/3 | 3/3 | 3/3 |
| 017_is_valid_ipv4 | medium | 3/3 | 3/3 | 3/3 |
| 018_lru_cache | hard | 3/3 | 3/3 | 3/3 |
| 019_topological_order | hard | 3/3 | 3/3 | 3/3 |
| 020_free_slots | hard | 3/3 | 3/3 | 3/3 |

## Pairwise comparison (per task, mean hidden-test share over its reps; sign test)

| A vs B | A better | B better | Ties | Two-sided p |
|---|---|---|---|---|
| F vs B0 | 1 | 0 | 19 | 1.000 |
| F vs B1 | 0 | 0 | 20 | 1.000 |
| B1 vs B0 | 1 | 0 | 19 | 1.000 |

## Failure types (runs that did not pass every hidden test)

| Config | Status / reason | Count |
|---|---|---|
| B0 | unverified / single_call | 1 |

Contested tests over all runs: 0.

With 20 tasks the statistical power is limited (design §15.3); the CI column is a Wilson 95% interval over all runs of a configuration.
