"""Import policy for generated code (design §5.2, §13).

The same rule as the sandbox runner's import stage (`execution/runner.py`, which has to
stay standard-library only and therefore keeps its own copy): a module is allowed if it is
in the standard library or in `policy.allowed_imports`, and it is not banned. The agents'
own checks use this module, so they never reject code the sandbox would accept, and never
accept code the sandbox would reject.
"""

from __future__ import annotations

import sys

from devteam.settings import PolicySettings


def import_problem(module: str, policy: PolicySettings) -> str | None:
    """Why importing `module` is not allowed, or None if it is allowed."""
    top = module.split(".")[0]
    if top in policy.banned_modules:
        return f"module `{top}` is banned in generated code"
    if top in sys.stdlib_module_names or top in policy.allowed_imports:
        return None
    return f"module `{top}` is not in the standard library"
