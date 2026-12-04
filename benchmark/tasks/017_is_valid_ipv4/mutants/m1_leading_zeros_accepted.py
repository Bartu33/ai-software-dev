def is_valid_ipv4(address: str) -> bool:
    parts = address.split(".")
    if len(parts) != 4:
        return False
    for part in parts:
        if not part or any(char not in "0123456789" for char in part):
            return False
        if int(part) > 255:
            return False
    return True
