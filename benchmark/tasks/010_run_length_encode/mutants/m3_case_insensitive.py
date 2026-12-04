def run_length_encode(text: str) -> str:
    parts: list[str] = []
    i = 0
    while i < len(text):
        j = i
        while j < len(text) and text[j].lower() == text[i].lower():
            j += 1
        parts.append(f"{text[i]}{j - i}")
        i = j
    return "".join(parts)
