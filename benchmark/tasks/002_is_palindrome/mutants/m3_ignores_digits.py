def is_palindrome(text: str) -> bool:
    chars = [c.lower() for c in text if c.isalpha()]
    return chars == chars[::-1]
