"""Choose a move with room to escape, then approach food."""

from collections import deque


def info():
    return {"apiversion": "1", "author": "CodeClash reference", "color": "#25774e"}


def start(game_state):
    pass


def end(game_state):
    pass


STEPS = {"up": (0, 1), "down": (0, -1), "left": (-1, 0), "right": (1, 0)}


def xy(point):
    return point["x"], point["y"]


def move(game_state):
    board, us = game_state["board"], game_state["you"]
    width, height = board["width"], board["height"]
    head = xy(us["head"])
    food = {xy(p) for p in board["food"]}
    blocked = {xy(p) for snake in board["snakes"] for p in snake["body"][:-1]}
    risky = set()
    for snake in board["snakes"]:
        if snake["id"] != us["id"] and snake["length"] >= us["length"]:
            x, y = xy(snake["head"])
            risky.update((x + dx, y + dy) for dx, dy in STEPS.values())

    def free(x, y):
        return 0 <= x < width and 0 <= y < height and (x, y) not in blocked

    def score(step):
        dx, dy = STEPS[step]
        cell = head[0] + dx, head[1] + dy
        if not free(*cell):
            return (-1,)
        seen = {cell}
        queue = deque([cell])
        while queue:
            x, y = queue.popleft()
            for a, b in STEPS.values():
                pos = x + a, y + b
                if free(*pos) and pos not in seen:
                    seen.add(pos)
                    queue.append(pos)
        distance = min(
            (abs(x - cell[0]) + abs(y - cell[1]) for x, y in food), default=0
        )
        return (
            cell not in risky,
            min(len(seen), us["length"] + 6),
            -distance,
            len(seen),
        )

    return {"move": max(STEPS, key=score)}


if __name__ == "__main__":
    from server import run_server

    run_server({"info": info, "start": start, "move": move, "end": end})
