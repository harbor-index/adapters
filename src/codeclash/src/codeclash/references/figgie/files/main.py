"""Earn the spread and accumulate inexpensive cards across suits."""


def get_action(state):
    books, hand = state["books"], state["hand"]
    player, cash = state["position"], state["money"]
    choices = []
    for suit, book in books.items():
        bid, ask = book["bid"], book["ask"]
        if bid and bid["player"] != player and hand[suit] and bid["price"] >= 10:
            choices.append((bid["price"] - 6, "sell", suit))
        if ask and ask["player"] != player and ask["price"] <= min(5, cash):
            choices.append((7 - ask["price"], "buy", suit))
    if choices:
        _, action, suit = max(choices)
        return {"type": action, "suit": suit}
    for suit in sorted(hand, key=hand.get, reverse=True):
        ask = books[suit]["ask"]
        if hand[suit] and (not ask or ask["price"] > 14):
            return {"type": "ask", "suit": suit, "price": 14}
    for suit, book in books.items():
        bid = book["bid"]
        if cash >= 4 and (not bid or bid["price"] < 4):
            return {"type": "bid", "suit": suit, "price": 4}
    return {"type": "pass"}
