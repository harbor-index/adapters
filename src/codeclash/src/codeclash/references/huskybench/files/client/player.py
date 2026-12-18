"""Estimate showdown equity against an unseen hand and value-bet strong hands."""

import random

from eval7 import Card, Deck, evaluate
from bot import Bot
from type.poker_action import PokerAction


class SimplePlayer(Bot):
    def on_start(
        self,
        starting_chips,
        player_hands,
        blind_amount,
        big_blind_player_id,
        small_blind_player_id,
        all_players,
    ):
        self.hand = [Card(card) for card in player_hands]

    def on_round_start(self, round_state, remaining_chips):
        pass

    def get_action(self, round_state, remaining_chips):
        board = [Card(card) for card in round_state.community_cards]
        unseen = [card for card in Deck().cards if card not in self.hand + board]
        score = 0
        for _ in range(160):
            sample = random.sample(unseen, 7 - len(board))
            end_board = board + sample[2:]
            ours = evaluate(self.hand + end_board)
            theirs = evaluate(sample[:2] + end_board)
            score += (ours > theirs) + 0.5 * (ours == theirs)
        equity = score / 160
        committed = round_state.player_bets.get(str(self.id), 0)
        cost = max(0, round_state.current_bet - committed)
        # Size value bets so a legal call stays affordable for either stack.
        if equity >= 0.64 and round_state.round_num > 0:
            size = cost + min(600, max(40, round_state.pot))
            if size < remaining_chips // 4:
                return PokerAction.RAISE, size
        if round_state.current_bet == 0:
            return PokerAction.CHECK, 0
        if equity >= cost / max(1, round_state.pot + cost):
            return PokerAction.CALL, 0
        return PokerAction.FOLD, 0

    def on_end_round(self, round_state, remaining_chips):
        pass

    def on_end_game(self, round_state, player_score, all_scores, active_players_hands):
        pass
