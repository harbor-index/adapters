function robot(state, unit) {
    const enemies = state.objsByTeam(state.otherTeam);
    if (!enemies.length) return;
    let target = enemies[0];
    function priority(enemy) {
        return 20 * unit.coords.walkingDistanceTo(enemy.coords) + enemy.health;
    }
    for (const enemy of enemies) {
        if (priority(enemy) < priority(target)) target = enemy;
    }
    const direction = unit.coords.directionTo(target.coords);
    if (unit.coords.walkingDistanceTo(target.coords) === 1) {
        return Action.attack(direction);
    }
    for (const step of [direction, direction.rotateCw, direction.rotateCcw]) {
        const pos = unit.coords.add(step);
        if (!state.objByCoords(pos) && pos.x >= 0 && pos.y >= 0 &&
            pos.x < MAP_SIZE && pos.y < MAP_SIZE) return Action.move(step);
    }
}
