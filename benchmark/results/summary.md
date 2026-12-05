# Phase 6b benchmark results

## Summary per configuration

| Config | Runs | Reps | Aborted | Hidden pass (all tests) | 95% CI | Mean ± std over reps | Hidden tests passed | Own pass | Self-deception | Fix rounds | Tokens / run | Time / run |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| B0 | 60 | 3 | 0 | 97% | 89%-99% | 97% ± 3% | 99.8% | - | - | 0.00 | 1,160 | 4 s |
| B1 | 60 | 3 | 8 | 87% | 76%-93% | 87% ± 3% | 89.7% | 87% | 4% | 0.17 | 2,902 | 14 s |
| F-noex | 60 | 3 | 4 | 92% | 82%-96% | 92% ± 8% | 93.2% | 88% | 2% | 0.28 | 7,929 | 30 s |
| F-see | 60 | 3 | 6 | 87% | 76%-93% | 87% ± 3% | 89.7% | 82% | 2% | 0.32 | 9,380 | 34 s |
| F | 60 | 3 | 6 | 90% | 80%-95% | 90% ± 10% | 91.6% | 88% | 2% | 0.10 | 6,879 | 21 s |

## Per task: runs passing every hidden test (k / runs)

| Task | Difficulty | B0 | B1 | F-noex | F-see | F |
|---|---|---|---|---|---|---|
| 001_top_words | easy | 3/3 | 3/3 | 3/3 | 3/3 | 3/3 |
| 002_is_palindrome | easy | 3/3 | 3/3 | 3/3 | 2/3 | 3/3 |
| 003_roman_to_int | medium | 2/3 | 1/3 | 2/3 | 2/3 | 3/3 |
| 004_merge_intervals | medium | 3/3 | 3/3 | 3/3 | 3/3 | 3/3 |
| 005_shortest_path | hard | 3/3 | 3/3 | 3/3 | 3/3 | 3/3 |
| 006_min_meeting_rooms | hard | 3/3 | 3/3 | 2/3 | 3/3 | 1/3 |
| 007_chunk | easy | 3/3 | 3/3 | 3/3 | 2/3 | 3/3 |
| 008_dedupe | easy | 3/3 | 3/3 | 3/3 | 2/3 | 3/3 |
| 009_binary_to_int | easy | 3/3 | 3/3 | 3/3 | 3/3 | 3/3 |
| 010_run_length_encode | easy | 3/3 | 2/3 | 3/3 | 3/3 | 3/3 |
| 011_second_largest | easy | 3/3 | 3/3 | 3/3 | 3/3 | 2/3 |
| 012_eval_expression | medium | 3/3 | 2/3 | 3/3 | 2/3 | 2/3 |
| 013_parse_duration | medium | 3/3 | 3/3 | 3/3 | 2/3 | 3/3 |
| 014_summarize_ranges | medium | 3/3 | 2/3 | 3/3 | 3/3 | 3/3 |
| 015_spiral_order | medium | 3/3 | 3/3 | 3/3 | 3/3 | 3/3 |
| 016_wrap_text | medium | 3/3 | 3/3 | 3/3 | 3/3 | 2/3 |
| 017_is_valid_ipv4 | medium | 3/3 | 2/3 | 2/3 | 3/3 | 3/3 |
| 018_lru_cache | hard | 3/3 | 3/3 | 2/3 | 1/3 | 2/3 |
| 019_topological_order | hard | 2/3 | 1/3 | 3/3 | 3/3 | 3/3 |
| 020_free_slots | hard | 3/3 | 3/3 | 2/3 | 3/3 | 3/3 |

## Pairwise comparison (per task, mean hidden-test share over its reps; sign test)

| A vs B | A better | B better | Ties | Two-sided p |
|---|---|---|---|---|
| F vs F-see | 7 | 3 | 10 | 0.344 |
| F vs B0 | 2 | 5 | 13 | 0.453 |
| F vs B1 | 6 | 4 | 10 | 0.754 |
| B1 vs B0 | 0 | 6 | 14 | 0.031 |
| F vs F-noex | 3 | 4 | 13 | 1.000 |

## Failure types (runs that did not pass every hidden test)

| Config | Status / reason | Count |
|---|---|---|
| B0 | unverified / single_call | 2 |
| B1 | aborted / invalid_agent_output | 5 |
| B1 | passed / all_passed | 2 |
| B1 | aborted / all_models_failed | 1 |
| F-noex | aborted / invalid_agent_output | 2 |
| F-noex | aborted / all_models_failed | 2 |
| F-noex | passed / all_passed | 1 |
| F-see | aborted / invalid_agent_output | 6 |
| F-see | passed / all_passed | 1 |
| F-see | failed / max_attempts | 1 |
| F | aborted / all_models_failed | 3 |
| F | aborted / invalid_agent_output | 2 |
| F | passed / all_passed | 1 |

Contested tests over all runs: 3.

With 20 tasks the statistical power is limited (design §15.3); the CI column is a Wilson 95% interval over all runs of a configuration.
