"""Prioritize filling today's actual supply or sale requirement."""


def decide(observation):
    awi = observation.get("awi", {})
    selling = bool(awi.get("is_first_level"))
    need = awi.get("needed_sales" if selling else "needed_supplies")
    if not isinstance(need, (float, int)):
        return {}
    if observation.get("event") == "respond":
        offer = observation.get("current_offer")
        if offer and 0 < offer[0] <= need and offer[1] == awi.get("current_step"):
            return {"response": "accept"}
        if need <= 0:
            return {"response": "end"}
    fallback = observation.get("fallback_offer")
    issues = observation.get("nmi", {}).get("issues", [])
    if not fallback or len(issues) != 3 or need <= 0:
        return {}
    q, _, price = issues
    quantity = min(int(q["max"]), max(int(q["min"]), int(need)))
    return {"offer": [quantity, fallback[1], price["max" if selling else "min"]]}
