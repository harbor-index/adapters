"""Seeded oracle construction for PreferTripPlan.

Upstream ships no reference plans. This builds a real itinerary per task from the
travel database: enumerate tours, then run a seeded local search over hotels, meals,
attractions and transport. Preferences are judged by the upstream classes, so no
constraint is re-encoded here.
"""

import contextlib
import io
import itertools
import json
import math
import random
import time
import zlib
from functools import lru_cache

MEALS = ("breakfast", "lunch", "dinner")


class World:
    """Database view limited to entities every upstream lookup resolves identically."""

    def __init__(self, o, flights):
        self.o, self.cs, self.ep = o, o.cs, o.ep
        self.state = o.cs.city_state_map
        self.by_state = {}
        for c, s in self.state.items():
            self.by_state.setdefault(s, []).append(c)
        self.fl = {
            k: g
            for k, g in flights.groupby(
                ["OriginCityName", "DestCityName", "FlightDate"]
            )
        }
        with contextlib.redirect_stdout(io.StringIO()):
            self.db = o.ep._DB()

    def _clean(self, df, name_col, city_col, city, index):
        """Names that survive the 'Name, City' round trip and match exactly one row."""
        d = df[df[city_col] == city]
        names = d[name_col].astype(str)
        low = [self.ep._norm_name(n) for n in names]
        out = []
        for i, n in enumerate(names):
            s = f"{n.strip()}, {city}"
            if ";" in n or "\n" in n or n.strip() in ("", "-"):
                continue
            if self.cs.get_valid_name_city(s) != (n.strip(), city):
                continue
            if self.ep._parse_named_line(s) != [(n.strip(), city)]:
                continue
            if (
                sum(n.strip() in m for m in names) != 1
                or sum(low[i] in m for m in low) != 1
            ):
                continue
            row = index.get((city.lower(), low[i]))
            if row:
                out.append((s, row))
        return out

    @lru_cache(None)  # noqa: B019 - the instance lives as long as the process
    def restaurants(self, city):
        r = self._clean(
            self.cs.restaurants.data, "Name", "City", city, self.db._rest_ix
        )
        return [
            (s, x) for s, x in r if x["cost"] is not None and x["rating"] is not None
        ]

    @lru_cache(None)  # noqa: B019 - the instance lives as long as the process
    def attractions(self, city):
        return self._clean(
            self.cs.attractions.data, "Name", "City", city, self.db._attr_ix
        )

    @lru_cache(None)  # noqa: B019 - the instance lives as long as the process
    def hotels(self, city):
        r = self._clean(
            self.cs.accommodation.data, "NAME", "city", city, self.db._accom_ix
        )
        return [
            (s, x)
            for s, x in r
            if x["price"] and x["rating"] is not None and x["maximum_occupancy"]
        ]

    @lru_cache(None)  # noqa: B019 - the instance lives as long as the process
    def legs(self, a, b, date):
        """[(mode, text, entity, cost_fn_args)] usable from a to b on date."""
        out = []
        g = self.fl.get((a, b, date))
        if g is not None:
            for r in g.itertuples(index=False):
                num, price, dep, arr = r[0], r[1], r[2], r[3]
                # Upstream prices a flight by its number alone; skip numbers it would misprice.
                if r.official_price != price:
                    continue
                e = self.ep._transport_view(
                    "flight",
                    {
                        "flight_number": num,
                        "elapsed": r.ActualElapsedTime,
                        "date": date,
                        "origin": a,
                        "destination": b,
                        "price": float(price),
                        "Departure Time": dep,
                        "Arrival Time": arr,
                        "departure_time": self.ep._time_category(dep),
                        "arrival_time": self.ep._time_category(arr),
                    },
                )
                out.append(
                    (
                        "flight",
                        (
                            f"Flight Number: {num}, from {a} to {b}, "
                            f"Departure Time: {dep}, Arrival Time: {arr}"
                        ),
                        e,
                        float(price),
                    )
                )
        for mode, label in (("self-driving", "Self-driving"), ("taxi", "Taxi")):
            info = self.cs.googleDistanceMatrix.run_for_evaluation(a, b, mode=mode)
            row = self.db.lookup_ground(mode, a, b)
            if info["cost"] is None or row is None:
                continue
            out.append(
                (
                    mode,
                    (
                        f"{label}, from {a} to {b}, Duration: {info['duration']}, "
                        f"Distance: {info['distance']}, Cost: {info['cost']}"
                    ),
                    self.ep._transport_view(mode, row),
                    info["cost"],
                )
            )
        return out


def leg_cost(leg, people):
    if leg[0] == "flight":
        return leg[3] * people
    return leg[3] * math.ceil(people / (5 if leg[0] == "self-driving" else 4))


def split_rules(p):
    """Copy of a hydrated hotel whose combined rules ('No pets & No smoking') are split."""
    return {
        **p,
        "house_rules": [
            x.strip() for r in p["house_rules"] for x in r.split("&") if x.strip()
        ],
    }


class Task:
    def __init__(self, w, row):
        self.w, self.row = w, row
        self.lc = (
            json.loads(row["local_constraint"])
            if isinstance(row["local_constraint"], str)
            else row["local_constraint"]
        )
        raw = json.loads(row["preferences_json"])
        self.prefs = [w.ep.parse_preference(w.ep._casefold_literals(p)) for p in raw]
        self.uses_rules = "house_rules" in row["preferences_json"]
        self.people, self.days, self.k = (
            row["people_number"],
            row["days"],
            row["visiting_city_number"],
        )
        self.dates = [str(d)[:10] for d in row["date"]]
        (
            self.every,
            self.primary_mode,
            self.fallback_mode,
            self.meal_cap,
            self.stay_to_end,
        ) = {}, None, None, None, False
        for p in self.prefs:
            self._universal(p)
        self.wd = [
            "weekend" if w.ep._weekday_of(d).lower() in w.ep._WEEKEND else "weekday"
            for d in self.dates
        ]

    def _universal(self, p):
        """Collect predicates that a passing plan must satisfy on every entity of a type."""
        kind = type(p).__name__
        if kind == "AtomicPreference" and p.scope == "all":
            self.every.setdefault(p.entity_type.lower(), []).append(p._check_one)
        elif kind == "CompositePreference" and p.op == "AND":
            for q in p.children:
                self._universal(q)
        elif kind == "LexicographicPreference":
            self._universal(
                next(
                    iter(
                        vars(p)[k][0]
                        for k in (
                            "ordered_preferences",
                            "preferences",
                            "children",
                            "ordered",
                        )
                        if k in vars(p)
                    )
                )
            )
        elif kind == "CompensatoryPreference" and not p._cross_entity:
            self.every.setdefault(p.primary_ap.entity_type.lower(), []).append(
                lambda e: (
                    p.primary_ap._check_one(e)
                    or (p.margin_ap._check_one(e) and p.secondary_ap._check_one(e))
                )
            )
        elif (
            kind == "CompensatoryPreference"
            and p.primary_ap.entity_type == "Transportation"
        ):
            # Compensation is judged per day and no night is spent after the return leg, so
            # the fallback mode only ever passes with a room booked where the return leg ends.
            self.primary_mode, self.fallback_mode = (
                p.primary_ap._check_one,
                p.margin_ap._check_one,
            )
        elif (
            kind == "ScopedPreference"
            and type(p.inner).__name__ == "NumericPreference"
            and p.inner.attribute == "cost"
            and p.inner.direction == "min"
            and p.inner.threshold
            and [f.attribute for f in p.scope_filters] == ["meal_type"]
        ):
            self.meal_cap = (
                MEALS.index(p.scope_filters[0].value),
                float(p.inner.threshold[1]),
            )
        elif (
            kind == "TemporalPreference"
            and p.op == "hold_after"
            and p.subject_ap.entity_type == "Accommodation"
        ):
            # The window runs to the last day, so that day needs a stay as well.
            self.stay_to_end = True
        elif (
            kind == "NumericPreference"
            and p.threshold
            and (
                (p.direction, p.aggregation) in (("min", "max"), ("max", "min"))
                or p.aggregation == "avg"
                and (
                    p.threshold[3] == p.threshold[4]
                    if p.direction == "max"
                    else p.threshold[0] == p.threshold[1]
                )
            )
        ):
            q1, q3, lo, a = (
                p.threshold[1],
                p.threshold[3],
                p.direction == "min",
                p.attribute,
            )
            self.every.setdefault(p.entity_type.lower(), []).append(
                lambda e: (
                    e.get(a) is None or (float(e[a]) <= q1 if lo else float(e[a]) >= q3)
                )
            )

    def allowed(self, kind, e):
        if kind == "accommodation":
            e = {
                **e,
                "price_per_person": self.w.ep.per_person_accommodation_cost(
                    e["price"], e["maximum_occupancy"], self.people
                ),
            }
            return all(
                c(e) and (not self.uses_rules or c(split_rules(e)))
                for c in self.every.get(kind, ())
            )
        return all(c(e) for c in self.every.get(kind, ()))

    @lru_cache(None)  # noqa: B019 - the instance lives as long as the process
    def rest(self, c):
        return [x for x in self.w.restaurants(c) if self.allowed("restaurant", x[1])]

    @lru_cache(None)  # noqa: B019 - the instance lives as long as the process
    def attr(self, c):
        return [x for x in self.w.attractions(c) if self.allowed("attraction", x[1])]

    # -- tours ---------------------------------------------------------------
    def cities(self):
        if self.k == 1 and self.row["dest"] in self.w.state:
            return [(self.row["dest"],)]
        pool = [
            c for c in self.w.by_state.get(self.row["dest"], []) if c != self.row["org"]
        ]
        return list(itertools.permutations(pool, self.k))

    def hotel_ok(self, h, nights):
        rule, rt = self.lc.get("house rule"), (self.lc.get("room type") or "").lower()
        rules = " & ".join(h["house_rules"])
        if (h["minimum_nights"] or 1) > nights:
            return False
        if rule and f"No {rule}" in rules:
            return False
        t = h["room_type"]
        return {
            "": True,
            "not shared room": t != "Shared room",
            "shared room": t == "Shared room",
            "private room": t == "Private room",
            "entire home/apt": t == "Entire home/apt",
            "entire room": t == "Entire home/apt",
        }[rt]

    def tours(self):
        """Feasible (score, cities, nights, legs-per-day options), cheapest and most even first."""
        ban = {"no flight": "flight", "no self-driving": "self-driving"}.get(
            self.lc.get("transportation")
        )
        out = []
        splits = [
            s
            for s in itertools.product(range(1, self.days), repeat=self.k)
            if sum(s) == self.days - 1
        ]
        for cs in self.cities():
            if not all(len(self.rest(c)) > 2 and self.attr(c) for c in cs):
                continue
            stops = (self.row["org"], *cs, self.row["org"])
            for sp, late in itertools.product(
                splits,
                (1,) if self.stay_to_end else (0, 1) if self.primary_mode else (0,),
            ):
                hs = [
                    [
                        h
                        for h in self.w.hotels(c)
                        if self.hotel_ok(h[1], n)
                        and self.allowed("accommodation", h[1])
                    ]
                    for c, n in zip(cs, sp)
                ]
                if self.meal_cap:
                    cap = self.meal_cap[1]
                    if all(
                        x[1]["cost"] >= cap for c in cs for x in self.rest(c)
                    ) and any(
                        sum(x[1]["cost"] <= cap for x in self.rest(c)) < n - 1
                        for c, n in zip(cs, sp)
                    ):
                        continue
                if late:
                    hs.append(
                        [
                            h
                            for h in self.w.hotels(self.row["org"])
                            if self.hotel_ok(h[1], 1)
                            and self.allowed("accommodation", h[1])
                        ]
                    )
                if not all(hs):
                    continue
                move = [sum(sp[:i]) for i in range(self.k + 1)]
                legs = [
                    [
                        l
                        for l in self.w.legs(
                            stops[i], stops[i + 1], self.dates[move[i]]
                        )
                        if l[0] != ban
                        and self.allowed("transportation", l[2])
                        and (
                            not self.primary_mode
                            or (self.fallback_mode if late else self.primary_mode)(l[2])
                        )
                    ]
                    for i in range(self.k + 1)
                ]
                for kind in (("self-driving",), ("taxi",), ("flight", "taxi")):
                    ls = [[l for l in x if l[0] in kind] for x in legs]
                    if not all(ls):
                        continue
                    base = sum(min(leg_cost(l, self.people) for l in x) for x in ls)
                    stay = sum(
                        n
                        * min(
                            h[1]["price"]
                            * math.ceil(self.people / h[1]["maximum_occupancy"])
                            for h in H
                        )
                        for H, n in zip(hs, sp)
                    )
                    if late:
                        stay += min(
                            h[1]["price"]
                            * math.ceil(self.people / h[1]["maximum_occupancy"])
                            for h in hs[-1]
                        )
                    # necessary spend: three distinct meals on every non-travel day
                    food = (
                        sum(
                            sum(
                                sorted(x[1]["cost"] for x in self.rest(c))[
                                    : 3 * (n - 1)
                                ]
                            )
                            for c, n in zip(cs, sp)
                        )
                        * self.people
                    )
                    if base + stay + food > self.row["budget"]:
                        continue
                    uneven = max(sp) - min(sp)
                    out.append(
                        (uneven + 9 * late, base + stay, cs, sp, move, hs, ls, late)
                    )
        out.sort(
            key=lambda t: (
                t[0] + 4 * (t[1] > 0.6 * self.row["budget"]),
                t[1],
                t[2],
                t[3],
            )
        )
        return out

    # -- search --------------------------------------------------------------
    def search(self, tour, seed, iters):
        _, _, cs, sp, move, hs, ls, late = tour
        rng, w, D, people, budget = (
            random.Random(seed),
            self.w,
            self.days,
            self.people,
            self.row["budget"],
        )
        where = []  # per day: (city it starts in or None, city it ends in or None)
        for d in range(D):
            j = max(i for i in range(self.k + 1) if move[i] <= d)
            where.append(
                (
                    cs[j - 1] if j and move[j] == d else (None if d == 0 else cs[j]),
                    cs[j] if j < self.k else None,
                )
            )
        travel = set(move)
        R = {c: self.rest(c) for c in cs}
        A = {c: self.attr(c) for c in cs}
        mcity = [[(a or b) if m == 0 else (b or a) for m in range(3)] for a, b in where]
        acity = [(b or a) for a, b in where]
        # state
        S = {
            "h": [h for x, n in zip(hs, sp) for h in [rng.choice(x)] * n],
            "l": [min(x, key=lambda l: leg_cost(l, people)) for x in ls],
            "m": [[None] * 3 for _ in range(D)],
            "a": [[] for _ in range(D)],
        }
        S["h"] += [rng.choice(hs[-1])] * late
        used = set()

        def pick(pool):
            for _ in range(60):
                x = rng.choice(pool)
                if x[0] not in used:
                    return x

        def meals(d, m):
            pool = R[mcity[d][m]]
            if self.meal_cap and self.meal_cap[0] == m and rng.random() < 0.7:
                pool = [x for x in pool if x[1]["cost"] <= self.meal_cap[1]] or pool
            return pool

        for d in range(D):
            for m in range(3):
                if (d == 0 and m == 0) or (d == D - 1 and m == 2):
                    continue
                x = pick(meals(d, m))
                S["m"][d][m] = x
                if x:
                    used.add(x[0])
            x = pick(A[acity[d]])
            if x:
                used.add(x[0])
                S["a"][d] = [x]
        need = self.lc.get("cuisine") or []
        pn = {c: i for i, c in enumerate(dict.fromkeys(cs))}
        org_ix = len(pn) + 1

        def plan(strict=False):
            out = []
            for d in range(D):
                city = where[d][1] or self.row["org"]
                hotel = None
                if d < D - 1 + late:
                    h = S["h"][d][1]
                    hotel = {
                        **h,
                        "price_per_person": w.ep.per_person_accommodation_cost(
                            h["price"], h["maximum_occupancy"], people
                        ),
                    }
                    if strict:
                        hotel = split_rules(hotel)
                out.append(
                    {
                        "day": d + 1,
                        "date": self.dates[d],
                        "week_group": self.wd[d],
                        "travel_phase": "arrival"
                        if d == 0
                        else "departure"
                        if d == D - 1
                        else "stay",
                        "city": city,
                        "city_index": pn.get(city, org_ix - 1) + 1,
                        "attractions": [x[1] for x in S["a"][d]],
                        "restaurants": [
                            {**x[1], "meal_type": MEALS[m]}
                            for m, x in enumerate(S["m"][d])
                            if x
                        ],
                        "transportation": [S["l"][move.index(d)][2]]
                        if d in travel
                        else [],
                        "accommodation": hotel,
                    }
                )
            return out

        hm = {h[0]: h[1]["minimum_nights"] for x in hs for h in x}
        nights = [i for i, n in enumerate(sp) for _ in range(n)] + [self.k] * late

        def energy():
            cost = sum(leg_cost(l, people) for l in S["l"])
            cost += sum(
                h[1]["price"] * math.ceil(people / h[1]["maximum_occupancy"])
                for h in S["h"]
            )
            seen, missing = set(), 0
            for d in range(D):
                for x in S["m"][d]:
                    if x:
                        cost += x[1]["cost"] * people
                        seen.update(x[1]["cuisine"])
                    else:
                        missing += 1
            hard = (
                6 * max(0, cost - budget) / budget
                + (cost > budget)
                + sum(c not in seen for c in need)
            )
            for h, g in itertools.groupby(S["h"], key=lambda h: h[0]):
                hard += len(list(g)) < (hm[h] or 1)
            for d in range(D):
                if d not in travel:
                    hard += sum(x is None for x in S["m"][d]) + (not S["a"][d])
            soft = 0.02 * max(0, missing - 2) + 0.02 * sum(not a for a in S["a"])
            P = plan()
            variants = [P] + ([plan(True)] if self.uses_rules else [])
            for V in variants:
                for p in self.prefs:
                    r = p.evaluate(V)
                    if not r.passed:
                        hard += 1 + (1 - r.score)
                    elif r.trivial:
                        soft += 0.05
            return hard, soft

        cur = energy()
        best = cur
        snap = None
        for it in range(iters):
            if cur[0] == 0 and cur[1] == 0:
                break
            T = 0.6 * (1 - it / iters) ** 2 + 0.004
            u = rng.random()
            if u < 0.15:
                i = rng.randrange(self.k + late)
                h = rng.choice(hs[i])
                one = rng.randrange(len(nights)) if rng.random() < 0.25 else None
                arr, ix = S, "h"
                new = [
                    h
                    if (nights[n] == i if one is None else n == one and nights[n] == i)
                    else x
                    for n, x in enumerate(S["h"])
                ]
            elif u < 0.25:
                i = rng.randrange(self.k + 1)
                arr, ix, new = S["l"], i, rng.choice(ls[i])
            elif u < 0.72:
                d, m = rng.randrange(D), rng.randrange(3)
                new = None if d in travel and rng.random() < 0.15 else pick(meals(d, m))
                if new is None and d not in travel:
                    continue
                arr, ix = S["m"][d], m
            else:
                d = rng.randrange(D)
                L = list(S["a"][d])
                v = rng.random()
                if v < 0.25 and len(L) < 3:
                    x = pick(A[acity[d]])
                    L = L + [x] if x else L
                elif v < 0.45 and len(L) > (0 if d in travel else 1):
                    L.pop(rng.randrange(len(L)))
                elif L:
                    x = pick(A[acity[d]])
                    if x:
                        L[rng.randrange(len(L))] = x
                arr, ix, new = S["a"], d, L
            old = arr[ix]
            arr[ix] = new
            nxt = energy()
            delta = (nxt[0] + nxt[1]) - (cur[0] + cur[1])
            if delta <= 0 or rng.random() < math.exp(-delta / T):
                cur = nxt
                names = lambda v: (
                    []
                    if v is None
                    else [q[0] for q in v]
                    if isinstance(v, list)
                    else [v[0]]
                )
                if ix != "h" and arr is not S["l"]:
                    used.difference_update(names(old))
                    used.update(names(new))
                if cur < best or snap is None:
                    best = cur
                    snap = {
                        "h": list(S["h"]),
                        "l": list(S["l"]),
                        "m": [list(x) for x in S["m"]],
                        "a": [list(x) for x in S["a"]],
                    }
            else:
                arr[ix] = old
        if snap is None:
            snap = S
        S = snap
        return best, self.render(S, cs, move, where, travel)

    def render(self, S, cs, move, where, travel):
        out, stops = [], (self.row["org"], *cs, self.row["org"])
        for d in range(self.days):
            i = move.index(d) if d in travel else None
            city = (
                f"from {stops[i]} to {stops[i + 1]}" if i is not None else where[d][1]
            )
            m = [x[0] if x else "-" for x in S["m"][d]]
            att = "".join(x[0] + ";" for x in S["a"][d]) or "-"
            hotel = S["h"][d][0] if d < len(S["h"]) else "-"
            out.append(
                f"Day {d + 1}:\nCurrent City: {city}\nTransportation: {S['l'][i][1] if i is not None else '-'}\n"
                f"Breakfast: {m[0]}\nAttraction: {att}\nLunch: {m[1]}\nDinner: {m[2]}\nAccommodation: {hotel}\n"
            )
        return "\n".join(out)


def solve(w, row, limit_s=25.0, iters=2500):
    t0, task = time.time(), Task(w, row)
    tours = task.tours()
    proven = not tours
    if (
        proven
    ):  # no tour meets the necessary conditions: fall back to the best honest itinerary
        task.every, task.meal_cap, task.primary_mode, task.stay_to_end = (
            {},
            None,
            None,
            False,
        )
        task.rest.cache_clear()
        task.attr.cache_clear()
        tours = task.tours()
    if not tours:
        return {"id": row["id"], "status": "no_tour", "tours": 0}
    best, n = None, 0

    def attempt(tour, its):
        nonlocal best, n
        e, text = task.search(tour, zlib.crc32(f"{row['id']}/{n}".encode()), its)
        n += 1
        if best is None or e < best[0]:
            best = (e, text, n)
        return e

    for r in range(100):
        rng = random.Random(f"{row['id']}/{r}")
        pool = tours[:12] + rng.sample(tours, min(len(tours), 36)) if r else tours[:12]
        ranked = []
        for t in pool:  # short probes, then long runs on the most promising tours
            ranked.append((attempt(t, 250), len(ranked), t))
            if (
                best[0][0] == 0
                and best[0][1] <= 0.021 * r
                or time.time() - t0 > limit_s
            ):
                break
        for e, _, t in sorted(ranked, key=lambda x: x[:2])[:5]:
            if (
                best[0][0] == 0
                and best[0][1] <= 0.021 * r
                or time.time() - t0 > limit_s
            ):
                break
            attempt(t, iters)
        if best[0][0] == 0 and best[0][1] <= 0.021 * r or time.time() - t0 > limit_s:
            break
    return {
        "id": row["id"],
        "status": "ok" if best[0][0] == 0 else "unsolved",
        "energy": best[0],
        "plan": best[1],
        "late": best[1].rstrip().rsplit("Accommodation: ", 1)[1] != "-",
        "tours": len(tours),
        "proven": proven,
        "tries": n,
        "secs": round(time.time() - t0, 1),
    }
