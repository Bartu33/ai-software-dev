import re

_PART = re.compile(r"(\d+)([hms])")
_SECONDS = {"h": 3600, "m": 60, "s": 1}


def parse_duration(text: str) -> int:
    parts = _PART.findall(text)
    if not text or "".join(n + u for n, u in parts) != text:
        raise ValueError(f"not a duration: {text!r}")
    units = [u for _, u in parts]
    if len(set(units)) != len(units):
        raise ValueError(f"repeated unit: {text!r}")
    return sum(int(n) * _SECONDS[u] for n, u in parts)
