"""Claim contested space first, then follow the edge of the best chamber."""

from collections import deque

STEPS = {"N": (0, -1), "E": (1, 0), "S": (0, 1), "W": (-1, 0)}


def get_move(obs):
    board = obs["grid"]
    me = next(p for p in obs["players"] if p["id"] == obs["you"])
    heads = [(p["x"], p["y"]) for p in obs["players"] if p["alive"] and p != me]
    w, h = obs["width"], obs["height"]

    def adjacent(x, y):
        for dx, dy in STEPS.values():
            nx, ny = x + dx, y + dy
            if 0 <= nx < w and 0 <= ny < h and board[ny][nx] == -1:
                yield nx, ny

    def distances(sources):
        queue = deque(sources)
        result = dict.fromkeys(sources, 0)
        while queue:
            cell = queue.popleft()
            for dest in adjacent(*cell):
                if dest not in result:
                    result[dest] = 1 + result[cell]
                    queue.append(dest)
        return result

    theirs = distances(heads)
    scores = {}
    for direction, (dx, dy) in STEPS.items():
        target = (me["x"] + dx, me["y"] + dy)
        if target not in set(adjacent(me["x"], me["y"])):
            continue
        ours = distances([target])
        territory = sum(
            (dist + 1 < theirs.get(cell, w * h + 2))
            + (dist + 1 <= theirs.get(cell, w * h + 2))
            for cell, dist in ours.items()
        )
        degree = sum(1 for _ in adjacent(*target))
        scores[direction] = (
            theirs.get(target) != 1,
            territory,
            len(ours),
            -degree,
            direction == me["dir"],
        )
    return max(scores, key=scores.get) if scores else me["dir"]
