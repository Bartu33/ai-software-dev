"""Extracts the source code of failing tests from the test files.

In `fix` mode the Developer only sees the source of the failing tests (design §4.2).
"""

from __future__ import annotations

import ast


def extract_test_source(file_source: str, test_name: str) -> str | None:
    """Return the source of a test named `test_x[param]` or `TestCls::test_x`.

    Decorators (such as `@pytest.mark.parametrize`) are included, because the
    parameters are often more informative than the test body itself.
    """
    base = test_name.split("[", 1)[0].split("::")[-1].split(".")[-1]
    try:
        tree = ast.parse(file_source)
    except SyntaxError:
        return None
    lines = file_source.splitlines()
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name == base:
            start = min([node.lineno, *(d.lineno for d in node.decorator_list)])
            end = node.end_lineno or node.lineno
            return "\n".join(lines[start - 1 : end])
    return None
