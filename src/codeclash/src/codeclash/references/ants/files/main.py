"""Route individual harvesters while coordinating local focus-fire and hill defense."""

from collections import deque

DIRECTIONS = {"N": (-1, 0), "S": (1, 0), "E": (0, 1), "W": (0, -1)}
water = set()
route_cache = {}
known_food = set()


def do_turn(obs):
    rows, cols, turn = obs["rows"], obs["cols"], obs["turn"]

    def mirror(cell):
        return (cell[0] + rows // 2) % rows, (cell[1] + cols // 2) % cols

    def distance(a, b):
        dy, dx = abs(a[0] - b[0]), abs(a[1] - b[1])
        return min(dy, rows - dy) ** 2 + min(dx, cols - dx) ** 2

    if turn == 1:
        water.clear()
        route_cache.clear()
        known_food.clear()
    visible_water = {tuple(cell[:2]) for cell in obs["water"]}
    # The two-player arena generates terrain and food in symmetric pairs.
    discovered = visible_water | {mirror(cell) for cell in visible_water}
    if discovered - water:
        water.update(discovered)
        route_cache.clear()
    ants = {tuple(a[:2]) for a in obs["my_ants"]}
    enemies = {tuple(a[:2]) for a in obs["enemy_ants"]}
    visible_food = {tuple(f[:2]) for f in obs["food"]}
    for cell in list(known_food):
        if cell not in visible_food and any(
            distance(cell, a) <= obs["viewradius2"] for a in ants
        ):
            known_food.discard(cell)
    new_food = visible_food - known_food
    known_food.update(visible_food)
    known_food.update(
        mirror(f)
        for f in new_food
        if not any(distance(mirror(f), a) <= obs["viewradius2"] for a in ants)
    )
    homes = {tuple(h[:2]) for h in obs["my_hills"]}
    hills = {tuple(h[:2]) for h in obs["enemy_hills"]} or {mirror(h) for h in homes}

    def options(cell):
        for direction, (dy, dx) in DIRECTIONS.items():
            dest = (cell[0] + dy) % rows, (cell[1] + dx) % cols
            if dest not in water:
                yield dest, direction

    def field(target):
        if target not in route_cache:
            dist = {target: 0}
            todo = deque([target])
            while todo:
                cell = todo.popleft()
                for dest, _ in options(cell):
                    if dest not in dist:
                        dist[dest] = dist[cell] + 1
                        todo.append(dest)
            route_cache[target] = dist
        return route_cache[target]

    for target in set(route_cache) - known_food - hills:
        del route_cache[target]
    priorities = sorted((field(t).get(a, 1000), t, a) for t in known_food for a in ants)
    assigned, claimed = {}, set()
    for _, target, ant in priorities:
        if target not in claimed and ant not in assigned:
            assigned[ant] = target
            claimed.add(target)

    # Estimate focus-fire support in a neighborhood one enemy move larger than attack range.
    support = {e: sum(distance(a, e) <= 10 for a in ants) for e in enemies}
    enemies_at = {}
    for e in enemies:
        for dy in range(-3, 4):
            for dx in range(-3, 4):
                if dx * dx + dy * dy <= 10:
                    cell = (e[0] + dy) % rows, (e[1] + dx) % cols
                    enemies_at.setdefault(cell, []).append(e)
    danger_home = {e for e in enemies if any(distance(e, h) < 80 for h in homes)}
    occupied = set(ants)
    actions = []
    for ant in sorted(ants, key=lambda a: (a not in homes, a not in assigned)):
        occupied.remove(ant)
        target = assigned.get(ant)
        if target is None:
            targets = danger_home or hills
            target = min(targets, key=lambda t: distance(ant, t), default=None)
        choices = [(p, d) for p, d in options(ant) if p not in occupied]
        choices.append((ant, None))

        def utility(pair):
            p, _ = pair
            contacts = enemies_at.get(p, [])
            near = [e for e in contacts if distance(p, e) <= obs["attackradius2"]]
            crowd = len(near) + 0.4 * (len(contacts) - len(near))
            strength = min((support[e] for e in contacts), default=0)
            battle = 0
            if contacts:
                if strength <= crowd + 0.8:
                    battle = -7 * len(near) - 2 * crowd
                else:
                    battle = 5 * len(near)
            if target in known_food or target in hills:
                travel = field(target).get(p, 1000)
            else:
                travel = distance(p, target) ** 0.5 if target else 0
            return (p not in homes, 30 * (p in hills) + battle - travel, p != ant)

        dest, direction = max(choices, key=utility)
        occupied.add(dest)
        if direction:
            actions.append([ant[0], ant[1], direction])
    return actions
