package mysubmission;

import battlecode.common.*;
import java.util.Random;

public strictfp class RobotPlayer {
    private static final Direction[] STEPS = {
        Direction.NORTH, Direction.NORTHEAST, Direction.EAST, Direction.SOUTHEAST,
        Direction.SOUTH, Direction.SOUTHWEST, Direction.WEST, Direction.NORTHWEST
    };

    public static void run(RobotController rc) {
        Random rng = new Random(rc.getID());
        MapLocation home = rc.getLocation();
        MapLocation goal = home;
        while (true) {
            try {
                MapLocation here = rc.getLocation();
                if (rc.getType() == RobotType.HEADQUARTERS) {
                    if (rc.canBuildAnchor(Anchor.STANDARD)) rc.buildAnchor(Anchor.STANDARD);
                    for (MapLocation tile : rc.getAllLocationsWithinRadiusSquared(here, 9)) {
                        if (rc.canBuildRobot(RobotType.CARRIER, tile)) rc.buildRobot(RobotType.CARRIER, tile);
                    }
                } else if (rc.getType() == RobotType.CARRIER) {
                    for (RobotInfo ally : rc.senseNearbyRobots(-1, rc.getTeam())) {
                        if (ally.getType() == RobotType.HEADQUARTERS) home = ally.getLocation();
                    }
                    if (rc.canTakeAnchor(home, Anchor.STANDARD)) rc.takeAnchor(home, Anchor.STANDARD);
                    if (rc.canPlaceAnchor()) rc.placeAnchor();
                    MapLocation target = null;
                    if (rc.getAnchor() != null) {
                        for (int island : rc.senseNearbyIslands()) {
                            if (rc.senseTeamOccupyingIsland(island) != Team.NEUTRAL) continue;
                            for (MapLocation tile : rc.senseNearbyIslandLocations(island)) {
                                if (target == null || here.distanceSquaredTo(tile) < here.distanceSquaredTo(target)) target = tile;
                            }
                        }
                    } else {
                        for (ResourceType type : new ResourceType[]{ResourceType.MANA, ResourceType.ADAMANTIUM}) {
                            int load = rc.getResourceAmount(type);
                            if (load > 0 && rc.canTransferResource(home, type, load)) rc.transferResource(home, type, load);
                        }
                        if (rc.getWeight() >= 30) target = home;
                        else for (WellInfo well : rc.senseNearbyWells()) {
                            MapLocation tile = well.getMapLocation();
                            if (rc.canCollectResource(tile, -1)) rc.collectResource(tile, -1);
                            if (target == null || here.distanceSquaredTo(tile) < here.distanceSquaredTo(target)) target = tile;
                        }
                    }
                    if (target == null) {
                        if (here.distanceSquaredTo(goal) <= 4 || rng.nextInt(12) == 0)
                            goal = new MapLocation(rng.nextInt(rc.getMapWidth()), rng.nextInt(rc.getMapHeight()));
                        target = goal;
                    }
                    Direction best = null;
                    int cost = Integer.MAX_VALUE, offset = rng.nextInt(8);
                    for (int i = 0; i < 8; i++) {
                        Direction step = STEPS[(offset + i) % 8];
                        int score = here.add(step).distanceSquaredTo(target);
                        if (rc.canMove(step) && score < cost) { best = step; cost = score; }
                    }
                    if (best != null) rc.move(best);
                }
            } catch (GameActionException e) { System.out.println(e.getMessage()); }
            Clock.yield();
        }
    }
}
