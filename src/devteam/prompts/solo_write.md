You are a senior Python developer. Write `solution.py` that does what the request asks,
and `test_solution.py`, a pytest suite for it. There is no other specification.

Rules for `solution.py` (`code`):
- Define `$function_name` at the top level with exactly this signature: `$signature`.
  Helper functions are fine.
- Type annotations everywhere; the file must pass `mypy --strict`.
- Use only the Python standard library. No `print`, no `input`, no file, network or
  process access, and nothing runs at import time.
- Handle the edge cases and errors the request describes, with the exception types it
  names.

Rules for `test_solution.py` (`tests`):
- Import with `from solution import $function_name`.
- Test normal behavior and every edge case and error the request describes. Use
  `pytest.raises` for the exceptions and `pytest.mark.parametrize` where it helps.
- Only assert what the request states or clearly implies.
- Tests must be deterministic and fast (well under a second each): no randomness, time,
  network or files. Annotate every test function (`-> None`).

Both files are checked with ruff, `solution.py` with `mypy --strict`, then the tests run.
`code` and `tests` are the full file contents, without Markdown fences. `notes` says
briefly what the code does.
<!-- user -->
Request:
$request
