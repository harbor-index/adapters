"""Choose a reachable volley and aim into tiles that opponents own."""

import math


def get_action(obs):
    own = obs["you"]["id"]
    player = next(p for p in obs["players"] if p["id"] == own)
    rival = next(p for p in obs["players"] if p["id"] != own)
    x, helmet = player["x"], player["y"]
    rules, field = obs["rules"], obs["field"]
    width, height = field["width"], field["height"]
    r, half, speed = (
        rules["ball_radius"],
        rules["player_half_width"],
        rules["player_speed"],
    )

    def advance(bx, by, vx, vy):
        bx, by = bx + vx, by + vy
        if bx < r or bx > width - r:
            bx = max(r, min(width - r, bx))
            vx = -vx
        if by < r or by > height - r:
            by = max(r, min(height - r, by))
            vy = -vy
        return bx, by, vx, vy

    candidates = []
    for ball in obs["balls"]:
        bx, by, vx, vy = (ball[k] for k in ("x", "y", "vx", "vy"))
        if abs(vx) + abs(vy) < 0.01:
            t = abs(bx - x) / speed + 4
        else:
            for t in range(1, 240):
                bx, by, vx, vy = advance(bx, by, vx, vy)
                if vy > 0 and by >= helmet - r:
                    break
            else:
                continue
        dist = abs(bx - x)
        priority = (
            dist
            + 0.08 * t
            + 3 * max(0, dist - t * speed - half)
            - 8 * (ball["color"] != own)
        )
        candidates.append((priority, bx, ball))
    if not candidates:
        return "NONE"
    _, hit, ball = min(candidates, key=lambda v: v[0])
    ground = height - rules["player_height"]
    # A stationary launch can be aimed off center. For moving balls, compare where
    # each candidate impact would paint and whether our player can reach its return.
    possible = []
    midpoint = x + speed * round((hit - x) / speed)
    for step in (-2, -1, 0, 1, 2):
        aim = min(width - half, max(half, midpoint + step * speed))
        offset = (hit - aim) / half
        if abs(offset) > 1:
            continue
        speed_ball = rules["ball_speed"]
        angle = offset * rules["max_bounce_angle"]
        vx, vy = speed_ball * math.sin(angle), -speed_ball * math.cos(angle)
        bx, by = hit, min(helmet, ground) - r
        touched = set()
        for t in range(160):
            bx, by, vx, vy = advance(bx, by, vx, vy)
            touched.add((int(by), int(bx)))
            if vy > 0 and by > ground - 1:
                break
        tiles = obs["tiles"]
        gain = sum(
            0 if tiles[row][col] == own else 1 if tiles[row][col] < 0 else 2
            for row, col in touched
        )
        # Opponents block walks at floor level. Keeping the next catch on our side
        # can secure several uninterrupted returns.
        accessible = (bx - rival["x"]) * (x - rival["x"]) >= 0
        value = gain + 10 * accessible + 0.6 * (abs(bx - rival["x"]) - abs(bx - hit))
        possible.append((value, aim))
    aim = max(possible, key=lambda v: v[0])[1] if possible else hit
    move = "LEFT" if aim < x - 0.24 else "RIGHT" if aim > x + 0.24 else "NONE"
    jump = (
        player["can_jump"]
        and abs(x - ball["x"]) < half + 0.7
        and 0 < helmet - ball["y"] < 5
        and ball["vy"] >= -0.01
    )
    # Jump over a blocking player when pursuing a ball on the far side.
    if (
        player["can_jump"]
        and (aim - rival["x"]) * (x - rival["x"]) < 0
        and abs(x - rival["x"]) < 2.5
    ):
        jump = True
    if jump:
        return {"RIGHT": "JUMP_RIGHT", "LEFT": "JUMP_LEFT", "NONE": "JUMP"}[move]
    return move
