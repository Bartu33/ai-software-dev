def is_palindrome(text: str) -> bool:
    chars = list(text.lower())
    return chars == chars[::-1]
