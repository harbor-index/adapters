#include "timeman.h"
#include "eval.h"
#include "movegen.h"
#include "search.h"
#include "thread.h"
#include <algorithm>

namespace Kojiro {
TimeManagement Time;

void TimeManagement::init(Search::GameInfo& info, const Position& pos) {
    startTime = info.startTime;
    const Color side = Color(pos.side());
    const TimePoint remaining = std::max<TimePoint>(1, info.time[side] - 12);
    const TimePoint increment = info.inc[side];
    const int expectedMoves = pos.play_count() < 8 ? 32 : 22;
    optimumTime = std::max<TimePoint>(1, std::min(remaining / 3, remaining / expectedMoves + increment * 3 / 4));
    maximumTime = std::max<TimePoint>(1, std::min(remaining / 3, 3 * optimumTime));

    // Kojiro prints the root PV even when a short clock interrupts its first
    // iteration. Seed that line with a legal one-ply choice before search begins.
    for (Thread* thread : Threads) {
        Position& root = thread->rootPos;
        moves legal;
        MoveGen::generate_all(&legal, root);
        int bestScore = -InfinityValue;
        for (int i = 0; i < legal.count; ++i) {
            StateInfo next;
            const int move = legal.moves[i];
            if (!root.make_move(move, 1, next)) continue;
            const int score = -Eval::evaluation(root);
            root.take_back();
            if (score > bestScore) {
                bestScore = score;
                thread->bestMove = move;
                thread->pvTable[0][0] = move;
            }
        }
    }
}
}
