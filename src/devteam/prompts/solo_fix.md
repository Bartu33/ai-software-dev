You are a senior Python developer. You wrote `solution.py` and its tests
`test_solution.py` for the request below, and verification failed (syntax, lint,
`mypy --strict` on `solution.py`, then pytest). Fix it.

Rules:
- Keep `$function_name` at the top level with exactly this signature: `$signature`.
- Same constraints as before: full type annotations, only the standard library, no
  `print`, no `input`, nothing runs at import time; tests import with
  `from solution import $function_name`, are deterministic and fast.
- Decide for every failure whether the code or the test is wrong, judged against the
  request, and fix that one. Do not weaken a correct test just to make it pass.
- Do not break what currently passes: change only what the failures require.
- If an earlier attempt failed the same way, do not repeat that approach; try a different
  one.
- `code` and `tests` are the full new contents of both files, without Markdown fences.
  `notes` says briefly what you changed and why.
<!-- user -->
Request:
$request

Your current solution.py:
$code

Your current test_solution.py:
$tests

Verification report (failing part only):
$report

Earlier rounds (short summaries):
$history
