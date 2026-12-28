"""Conservative bidding and tricks taken at the lowest sufficient cost."""

RANKS = "23456789TJQKA"


def get_bid(game_state):
    hand = game_state["hand"]
    points = sum({"A": 4, "K": 3, "Q": 2, "J": 1}.get(c[0], 0) for c in hand)
    legal = game_state["legal_bids"]
    bids = [r for r in game_state["bids"] if r["bid"][0].isdigit()]
    if bids and bids[-1]["position"] % 2 == game_state["position"] % 2:
        return "PASS"
    if bids and "DOUBLE" in legal and int(bids[-1]["bid"][0]) >= 4 and points >= 7:
        return "DOUBLE"
    longest = max("SHDC", key=lambda s: (sum(c[1] == s for c in hand), s in "SH"))
    for b in ("1NT" if points >= 15 else "PASS", "1" + longest):
        if points >= 10 and b in legal and b != "PASS":
            return b
    return "PASS"


def play_card(game_state):
    legal = game_state["legal_cards"]
    trick = game_state["current_trick"]
    trump = game_state["contract"]["suit"]
    if not trick:
        return max(legal, key=lambda c: (c[0] == "A", RANKS.index(c[0]), c[1] != trump))
    lead = trick[0]["card"][1]

    def strength(card):
        return (card[1] == trump, card[1] == lead, RANKS.index(card[0]))

    winning = max(trick, key=lambda r: strength(r["card"]))

    def cheap(c):
        return (c[1] == trump, RANKS.index(c[0]))

    if winning["position"] % 2 != game_state["position"] % 2:
        can_win = [c for c in legal if strength(c) > strength(winning["card"])]
        if can_win:
            if len(trick) == 3:
                return min(can_win, key=cheap)
            return max(can_win, key=strength)
    return min(legal, key=cheap)
