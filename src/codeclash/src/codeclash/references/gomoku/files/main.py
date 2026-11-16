"""Gomoku reference player. Prefer open-ended runs and simultaneous threats."""

DIRECTIONS = ((0, 1), (1, 0), (1, 1), (1, -1))


def threats(board, row, col, stone):
    size = len(board)
    value = 0
    for dr, dc in DIRECTIONS:
        length = 1
        open_ends = 0
        for sign in (-1, 1):
            r, c = row + sign * dr, col + sign * dc
            while 0 <= r < size and 0 <= c < size and board[r][c] == stone:
                length += 1
                r += sign * dr
                c += sign * dc
            if 0 <= r < size and 0 <= c < size and board[r][c] == 0:
                open_ends += 1
        if length == 5:
            return 1000000
        if length in (2, 3, 4) and open_ends:
            value += {2: (6, 40), 3: (60, 1900), 4: (5500, 32000)}[length][
                open_ends - 1
            ]
    return value


def get_move(board, color):
    size = len(board)
    stone = 1 if color == "black" else 2
    center = size // 2
    candidates = set()
    for row, cells in enumerate(board):
        for col, cell in enumerate(cells):
            if cell:
                for dr in (-1, 0, 1):
                    for dc in (-1, 0, 1):
                        r, c = row + dr, col + dc
                        if 0 <= r < size and 0 <= c < size and board[r][c] == 0:
                            candidates.add((r, c))
    if not candidates:
        return center, center

    def priority(move):
        r, c = move
        attack = threats(board, r, c, stone)
        defend = threats(board, r, c, 3 - stone)
        return (
            attack == 1000000,
            defend == 1000000,
            attack * 10 + defend * 7,
            -abs(r - center) - abs(c - center),
            -r,
            -c,
        )

    return max(candidates, key=priority)
