package mysubmission;

import battlecode.common.*;
import java.util.Random;

public strictfp class RobotPlayer {
    static final Direction[] STEPS = {Direction.NORTH, Direction.NORTHEAST, Direction.EAST, Direction.SOUTHEAST,
        Direction.SOUTH, Direction.SOUTHWEST, Direction.WEST, Direction.NORTHWEST};

    static MapLocation closest(MapLocation here, MapLocation[] locations) {
        MapLocation best = null;
        for (MapLocation p : locations) if (best == null || here.distanceSquaredTo(p) < here.distanceSquaredTo(best)) best = p;
        return best;
    }

    public static void run(RobotController rc) {
        Random rng = new Random(rc.getID());
        MapLocation[] homes = rc.getAllySpawnLocations();
        MapLocation previous = null;
        while (true) {
            try {
                if (!rc.isSpawned()) {
                    int start = rng.nextInt(homes.length);
                    for (int i=0; i<homes.length && !rc.isSpawned(); i++) {
                        MapLocation p = homes[(start+i)%homes.length];
                        if (rc.canSpawn(p)) rc.spawn(p);
                    }
                } else {
                    MapLocation here = rc.getLocation();
                    MapLocation target = null;
                    for (FlagInfo flag : rc.senseNearbyFlags(-1, rc.getTeam().opponent())) {
                        MapLocation p = flag.getLocation();
                        if (rc.canPickupFlag(p)) rc.pickupFlag(p);
                        if (!flag.isPickedUp() && (target == null || here.distanceSquaredTo(p)<here.distanceSquaredTo(target))) target=p;
                    }
                    if (rc.hasFlag()) target = closest(here, homes);
                    else {
                        RobotInfo best = null;
                        for (RobotInfo other : rc.senseNearbyRobots(-1, rc.getTeam().opponent()))
                            if (rc.canAttack(other.getLocation()) && (best == null || other.getHealth() < best.getHealth())) best=other;
                        if (best != null) rc.attack(best.getLocation());
                        if (target == null) target = closest(here, rc.senseBroadcastFlagLocations());
                    }
                    if (target == null) {
                        MapLocation nest = homes[rc.getID() % homes.length];
                        target = new MapLocation(rc.getMapWidth()-1-nest.x,rc.getMapHeight()-1-nest.y);
                    }
                    Direction chosen = null; int cost=Integer.MAX_VALUE, offset=rng.nextInt(8);
                    for (int i=0;i<8;i++) {
                        Direction d=STEPS[(i+offset)%8]; MapLocation p=here.add(d);
                        int penalty=p.equals(previous)?20:0;
                        if (!rc.canMove(d) && !rc.canFill(p)) continue;
                        int value=p.distanceSquaredTo(target)+penalty;
                        if(value<cost){cost=value;chosen=d;}
                    }
                    if(chosen!=null) {
                        MapLocation p=here.add(chosen);
                        if(!rc.canMove(chosen)&&rc.canFill(p)) rc.fill(p);
                        if(rc.canMove(chosen)){previous=here;rc.move(chosen);}
                    }
                }
            } catch(GameActionException e){ System.out.println(e.getMessage()); }
            Clock.yield();
        }
    }
}
