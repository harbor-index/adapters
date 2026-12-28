"""Clear wooden tiles and move the units away from active hazard cells."""

from collections import deque

MOVES = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}


def next_actions(game_state):
    board = game_state["world"]
    cells = {tuple(e["coordinates"]): e["type"] for e in game_state["entities"]}
    units = game_state["unit_state"]
    occupied = {tuple(u["coordinates"]) for u in units.values() if u["hp"] > 0}
    rules = game_state.get("config", {})
    radius = rules.get("blast_radius", 3)
    danger = {p for p, kind in cells.items() if kind == "x"}
    clearing = set()

    def rays(pos):
        yield pos
        for dx, dy in MOVES.values():
            for i in range(1, radius + 1):
                p = pos[0] + dx * i, pos[1] + dy * i
                if cells.get(p) == "m":
                    break
                yield p
                if cells.get(p) == "w":
                    break

    for p, kind in cells.items():
        if kind == "b":
            danger.update(rays(p))
        if kind == "w":
            for dx, dy in MOVES.values():
                clearing.add((p[0] + dx, p[1] + dy))

    actions = {}
    for uid in game_state["agents"][game_state["connection"]["agent_id"]]["unit_ids"]:
        unit = units[uid]
        if unit["hp"] <= 0:
            continue
        start = tuple(unit["coordinates"])
        queue = deque([(start, "stay", 0)])
        visited = {start}
        options = []
        while queue:
            p, first, distance = queue.popleft()
            options.append((p, first, distance))
            for move, (dx, dy) in MOVES.items():
                q = p[0] + dx, p[1] + dy
                if not (0 <= q[0] < board["width"] and 0 <= q[1] < board["height"]):
                    continue
                if q in visited or q in occupied or q in cells:
                    continue
                if p not in danger and q in danger:
                    continue
                visited.add(q)
                queue.append((q, move if distance == 0 else first, distance + 1))
        if start in danger:
            choice = next((first for p, first, _ in options if p not in danger), "stay")
        elif (
            start in clearing
            and unit.get("inventory", {}).get("bombs", 0) > 0
            and any(
                p not in set(rays(start)) and d < rules.get("bomb_timer", 6)
                for p, _, d in options
            )
        ):
            choice = "bomb"
            danger.update(rays(start))
        else:
            choice = next(
                (first for p, first, _ in options if p in clearing and p not in danger),
                "stay",
            )
        actions[uid] = choice
        if choice in MOVES:
            dx, dy = MOVES[choice]
            occupied.add((start[0] + dx, start[1] + dy))
    return actions
