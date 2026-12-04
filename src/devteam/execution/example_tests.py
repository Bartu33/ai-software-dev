"""Generates `test_examples.py` from the examples in the spec (design §5.1).

No LLM is involved. The `Spec` validators already guarantee that `call`,
`expected` and `raises` are valid Python, so they can be written verbatim.
"""

from __future__ import annotations

import builtins

from devteam.schemas import MODULE_NAME, Spec

HEADER = "# auto-generated - do not edit\n"

# test_examples.py when there are no example tests (`workflow.example_tests: false`, and the
# benchmark's B1). The runner's full mode needs at least one test in the file; this one
# always passes, so it never routes work to an agent or changes a pass into a failure.
PLACEHOLDER = (
    '"""Placeholder: no example tests in this run."""\n\n\n'
    "def test_no_example_tests() -> None:\n"
    "    assert True\n"
)

# A non-builtin exception name in `raises` (e.g. a custom class) is imported
# from the solution module.
_BUILTIN_EXCEPTIONS = {
    name
    for name, obj in vars(builtins).items()
    if isinstance(obj, type) and issubclass(obj, BaseException)
}


def render_example_tests(spec: Spec) -> str:
    custom = sorted(
        {e.raises for e in spec.examples if e.raises and e.raises not in _BUILTIN_EXCEPTIONS}
    )
    imports = ", ".join([spec.function_name, *custom])
    lines = [HEADER]
    if any(e.raises for e in spec.examples):
        lines.append("import pytest")
    lines += [f"from {MODULE_NAME} import {imports}", ""]

    for i, example in enumerate(spec.examples, start=1):
        lines.append("")
        lines.append(f"def test_example_{i}() -> None:")
        if example.note:
            lines.append(f"    # {example.note.splitlines()[0]}")
        if example.raises:
            lines.append(f"    with pytest.raises({example.raises}):")
            lines.append(f"        {example.call}")
        else:
            lines.append(f"    assert {example.call} == {example.expected}")
    return "\n".join(lines) + "\n"
