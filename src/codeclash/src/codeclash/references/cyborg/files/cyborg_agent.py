"""On the first local process warning, briefly restrict one distant inbound peer."""

handled_warning = False
restricted_peer = None


def decide(observation, action_space):
    global handled_warning, restricted_peer
    drones = len(observation) // 6
    if drones < 2 or action_space.get("n") != 2 + 3 * drones:
        return 0

    if restricted_peer is not None:
        peer = restricted_peer
        restricted_peer = None
        return 2 + drones + peer

    if handled_warning or not observation[1 + drones]:
        return 0
    handled_warning = True
    own_x, own_y = observation[2 * drones + 2 : 2 * drones + 4]
    farthest = -1
    for offset in range(2 * drones + 4, len(observation), 4):
        peer, x, y, _ = observation[offset : offset + 4]
        if (x, y) == (0, 0):
            continue
        squared_distance = (own_x - x) ** 2 + (own_y - y) ** 2
        if squared_distance >= 30**2 and squared_distance > farthest:
            restricted_peer = peer
            farthest = squared_distance
    if restricted_peer is None:
        return 0
    return 2 + restricted_peer
