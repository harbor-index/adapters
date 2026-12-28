# ruff: noqa: F403, F405
"""Expand paint coverage using splashers and step towards fresh tiles."""

import random

# The game engine replaces this exact wildcard import with its turn API.
from battlecode25.stubs import *

STEPS = (
    Direction.NORTH,
    Direction.NORTHEAST,
    Direction.EAST,
    Direction.SOUTHEAST,
    Direction.SOUTH,
    Direction.SOUTHWEST,
    Direction.WEST,
    Direction.NORTHWEST,
)


def turn():
    here = get_location()
    if get_type().is_tower_type():
        start = random.randrange(8)
        for i in range(8):
            target = here.add(STEPS[(i + start) % 8])
            if can_build_robot(UnitType.SPLASHER, target):
                build_robot(UnitType.SPLASHER, target)
                break
        for bot in sense_nearby_robots(team=get_team().opponent()):
            if can_attack(bot.location):
                attack(bot.location)
                break
        return
    choices = list(STEPS)
    random.shuffle(choices)
    for d in sorted(
        choices,
        key=lambda d: can_move(d)
        and not sense_map_info(here.add(d)).get_paint().is_ally(),
        reverse=True,
    ):
        if can_move(d):
            move(d)
            break
    here = get_location()
    for tile in sense_nearby_map_infos():
        loc = tile.get_map_location()
        if not tile.get_paint().is_ally() and can_attack(loc):
            attack(loc)
            break
