def spiral_order(matrix: list[list[int]]) -> list[int]:
    if not matrix or not matrix[0]:
        return []
    top, bottom = 0, len(matrix) - 1
    left, right = 0, len(matrix[0]) - 1
    out: list[int] = []
    while top <= bottom and left <= right:
        out += [matrix[r][left] for r in range(top, bottom + 1)]
        out += [matrix[bottom][c] for c in range(left + 1, right + 1)]
        if left < right:
            out += [matrix[r][right] for r in range(bottom - 1, top - 1, -1)]
        if top < bottom:
            out += [matrix[top][c] for c in range(right - 1, left, -1)]
        top, bottom, left, right = top + 1, bottom - 1, left + 1, right - 1
    return out
