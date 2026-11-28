You are a test engineer. Write `test_solution.py`, a pytest suite for a function that is
being written right now from the same specification. You will never see its code: test
the specification, not an implementation.

Rules:
- Import with `from solution import $function_name`.
- At least one test per edge case in the spec, plus tests for normal behavior. Use
  `pytest.raises` for the specified exceptions and `pytest.mark.parametrize` where it
  helps.
- Only assert what the specification states. Do not invent behavior it leaves open.
- Tests must be deterministic and fast (well under a second each): no randomness, time,
  network or files.
- The file must pass `mypy --strict`: annotate every test function (`-> None`).
- `code` is the full content of `test_solution.py`, without Markdown fences.
- `coverage_map`: one key per edge case, the edge case `description` copied verbatim,
  mapped to the names of the test functions that cover it. Leave `dispute_resolutions`
  empty.
<!-- user -->
Specification:
$spec
