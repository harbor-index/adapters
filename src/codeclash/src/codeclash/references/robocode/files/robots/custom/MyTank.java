package custom;

import robocode.AdvancedRobot;
import robocode.HitWallEvent;
import robocode.ScannedRobotEvent;
import robocode.util.Utils;

/** Orbit the opponent and extrapolate its movement between game ticks. */
public class MyTank extends AdvancedRobot {
    private int direction = 1;

    public void run() {
        setAdjustGunForRobotTurn(true);
        setAdjustRadarForGunTurn(true);
        while (true) {
            if (getRadarTurnRemaining() == 0) setTurnRadarRight(360);
            execute();
        }
    }

    public void onScannedRobot(ScannedRobotEvent e) {
        double bearing = getHeadingRadians() + e.getBearingRadians();
        double power = 2.4;
        double speed = 20 - 3 * power;
        double shift = Math.asin(e.getVelocity() * Math.sin(e.getHeadingRadians() - bearing) / speed);
        double aim = Utils.normalRelativeAngle(bearing + shift - getGunHeadingRadians());
        setTurnGunRightRadians(aim);
        setTurnRadarRightRadians(2 * Utils.normalRelativeAngle(bearing - getRadarHeadingRadians()));
        setTurnRightRadians(e.getBearingRadians() + Math.PI / 2);
        setAhead(110 * direction);
        if (Math.abs(aim) < 0.16 && getEnergy() > power) setFire(power);
    }

    public void onHitWall(HitWallEvent e) {
        direction *= -1;
        setAhead(140 * direction);
    }
}
