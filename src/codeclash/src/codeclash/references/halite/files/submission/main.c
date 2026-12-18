#include "hlt.h"

int main(void) {
    GAME game = GetInit();
    SendInit("Border");
    while (1) {
        GetFrame(game);
        for (int x = 0; x < game.width; ++x) {
            for (int y = 0; y < game.height; ++y) {
                SITE tile = GetSiteFromXY(game, x, y);
                if (tile.owner != game.playertag) continue;
                int move = STILL, border = 0;
                double best = -1;
                for (int dir = NORTH; dir <= WEST; ++dir) {
                    SITE dest = GetSiteFromMovement(game, x, y, dir);
                    if (dest.owner == game.playertag) continue;
                    border = 1;
                    if (tile.strength <= dest.strength) continue;
                    double value = (dest.production + 1.0) / (dest.strength + 1.0);
                    if (dest.owner != 0) value += 20;
                    if (value > best) { move = dir; best = value; }
                }
                if (!border && tile.strength > 4 * tile.production) {
                    int nearest = game.width + game.height;
                    for (int dir = NORTH; dir <= WEST; ++dir) {
                        SITE next = tile;
                        for (int steps = 1; steps < nearest; ++steps) {
                            next = GetSiteFromMovement(game, next.x, next.y, dir);
                            if (next.x == x && next.y == y) break;
                            if (next.owner != game.playertag) {
                                move = dir; nearest = steps; break;
                            }
                        }
                    }
                }
                SetMove(game, x, y, move);
            }
        }
        SendFrame(game);
    }
}
