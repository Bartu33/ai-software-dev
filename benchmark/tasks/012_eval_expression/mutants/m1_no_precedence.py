def _tokens(expression: str) -> list[str]:
    tokens: list[str] = []
    i = 0
    while i < len(expression):
        char = expression[i]
        if char == " ":
            i += 1
        elif char in "0123456789":
            j = i
            while j < len(expression) and expression[j] in "0123456789":
                j += 1
            tokens.append(expression[i:j])
            i = j
        elif char in "+-*()":
            tokens.append(char)
            i += 1
        else:
            raise ValueError(f"unknown character {char!r}")
    return tokens


def evaluate(expression: str) -> int:
    tokens = _tokens(expression)
    pos = 0

    def peek() -> str | None:
        return tokens[pos] if pos < len(tokens) else None

    def take() -> str:
        nonlocal pos
        if pos >= len(tokens):
            raise ValueError("unexpected end of expression")
        pos += 1
        return tokens[pos - 1]

    def expr() -> int:
        value = factor()
        while peek() in ("+", "-", "*"):
            op = take()
            right = factor()
            if op == "+":
                value += right
            elif op == "-":
                value -= right
            else:
                value *= right
        return value

    def term() -> int:
        value = factor()
        while peek() == "*":
            take()
            value *= factor()
        return value

    def factor() -> int:
        token = take()
        if token == "(":
            value = expr()
            if take() != ")":
                raise ValueError("missing )")
            return value
        if token.isdigit():
            return int(token)
        raise ValueError(f"unexpected {token!r}")

    value = expr()
    if pos != len(tokens):
        raise ValueError(f"unexpected {tokens[pos]!r}")
    return value
