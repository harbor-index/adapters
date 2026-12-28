// Evaluate Kojiro positions in centipawns, blending opening and endgame tables once.
#include "eval.h"
#include <algorithm>
#include <bit>
#include <cstdlib>

namespace Kojiro::Eval {
namespace {
constexpr int material[2][6] = {{90, 325, 340, 500, 975, 0}, {105, 305, 325, 525, 935, 0}};
constexpr int phaseWeight[] = {0, 1, 1, 2, 4, 0};
using SquareTable = const int (*)[64];
constexpr SquareTable positions[] = {PawnPosValue, KnightPosValue, BishopPosValue,
                                      RookPosValue, QueenPosValue, KingPosValue};
int value[2][12][64];
}

void init_eval_masks() {
    for (int phase = MG; phase <= EG; ++phase) {
        for (int piece = W_PAWN; piece <= B_KING; ++piece) {
            const int kind = piece % 6;
            for (int sq = 0; sq < 64; ++sq) {
                const int perspective = piece < B_PAWN ? sq : sq ^ 56;
                int placement = positions[kind][phase][perspective];
                if (kind == KNIGHT && phase == MG) {
                    // Knights need central outposts and have few moves on the rim.
                    const int file = perspective % 8, rank = perspective / 8;
                    placement = 45 - 7 * (std::abs(2 * file - 7) + std::abs(2 * rank - 7));
                }
                const int sign = piece < B_PAWN ? 1 : -1;
                value[phase][piece][sq] = sign * (material[phase][kind] + placement);
            }
        }
    }
}

int evaluation(const Position& pos) {
    int opening = 0, endgame = 0, phase = 0;
    for (int piece = W_PAWN; piece <= B_KING; ++piece) {
        auto board = pos.bitboards(piece);
        const int count = std::popcount(board);
        phase += phaseWeight[piece % 6] * count;
        if (piece % 6 == BISHOP && count >= 2) {
            const int sign = piece < B_PAWN ? 1 : -1;
            opening += sign * 28;
            endgame += sign * 42;
        }
        while (board) {
            const int sq = std::countr_zero(board);
            opening += value[MG][piece][sq];
            endgame += value[EG][piece][sq];
            board &= board - 1;
        }
    }
    phase = std::min(24, phase);
    const int score = (opening * phase + endgame * (24 - phase)) / 24;
    return (pos.side() == WHITE ? score : -score) + 10;
}
}  // namespace Kojiro::Eval
