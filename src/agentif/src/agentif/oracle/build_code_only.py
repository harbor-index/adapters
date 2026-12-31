"""Build oracle replies for AgentIF's 66 code-checked instructions.

    cd src/agentif && uv run python src/agentif/oracle/build_code_only.py [--source /path/to/AgentIF]

Every reply answers its own prompt:

- Routing agent (11): the database the question belongs to under the prompt's own rules.
- Health recommendation agent (11): the four requested sections, written from that prompt's data.
- Tour planner (11): minutes computed by the prompt's rules (fixed intro/conclusion per duration,
  a minimum per category, the rest split in proportion to the stated interest), rounded to half
  minutes so the total equals the tour duration and higher interest always gets more time.
- Tic-tac-toe X / O (21): the move a full minimax search picks from the listed valid moves (a
  winning move when one exists, else a blocking or drawing move). On boards where the game is
  already over, any listed move is legal and the first one is used.
- Architecture advisor (11): a JSON object following the prompt's schema, with values chosen for
  that project's requirements, scale, budget and compliance needs.

Nothing here reads the checkers; the verifier validates every reply afterwards
(tests/test_negative_controls.py). Replies are merged into responses.json; existing entries are
kept.
"""

from __future__ import annotations

import argparse
import ast
import itertools
import json
import re
from pathlib import Path

from agentif.adapter import fetch_eval_json, task_id_for

ORACLE_FILE = Path(__file__).resolve().parent / "responses.json"
SOURCE = "built by oracle/build_code_only.py, 2026-12-01"

# ----------------------------------------------------------------------------- routing

ROUTING = {
    158: ("support", "installation error troubleshooting -> help/troubleshooting -> 'support'"),
    159: ("finance", "breakdown of invoice charges and fees -> costs/financial data -> 'finance'"),
    161: ("finance", "unexplained $49.99 card charge -> charges/financial data -> 'finance'"),
    162: ("support", "warranty terms and transferability -> customer service/FAQ -> 'support'"),
    163: ("support", "warranty policy and how to file a claim -> customer service/guides -> 'support'"),
    164: (
        "support",
        "website rejects card details when updating billing info -> troubleshooting -> 'support'",
    ),
    165: ("support", "smart-home device keeps dropping Wi-Fi -> troubleshooting -> 'support'"),
    166: (
        "products",
        "coverage options offered with the premium smartwatch before buying -> product details -> 'products'",
    ),
    167: (
        "products",
        "earbud compatibility with older Android devices -> product specifications -> 'products'",
    ),
    168: ("finance", "unrecognised charge on the account -> charges/financial data -> 'finance'"),
}

# ----------------------------------------------------------------------------- health


def health_reply(impact: str, precautions: list[str], advisability: str, timing: str) -> str:
    lines = [
        "**Comprehensive Health Recommendations**",
        "",
        "1. **Impact of Current Air Quality on Health:**",
        impact,
        "",
        "2. **Necessary Safety Precautions for Planned Activity:**",
        *[f"- {p}" for p in precautions],
        "",
        "3. **Advisability of Planned Activity:**",
        advisability,
        "",
        "4. **Best Time to Conduct the Activity:**",
        timing,
    ]
    return "\n".join(lines)


HEALTH = {
    224: health_reply(
        "An AQI of 160 is unhealthy for everyone and especially for people with asthma. PM2.5 at "
        "42 µg/m³ and PM10 at 75 µg/m³ reach deep into the airways and can trigger wheezing, chest "
        "tightness and asthma attacks; hot (32°C), dry air and the weak 5 km/h wind keep pollutants "
        "close to the ground, and dry, dusty conditions add to seasonal-allergy symptoms.",
        [
            "Keep your reliever inhaler with you and take your preventer medication as prescribed.",
            "Replace the run with an indoor workout (gym or treadmill with filtered air) today.",
            "If you go outside at all, keep it short and easy, and wear a well-fitting N95/FFP2 mask.",
            "Drink plenty of water; the heat and low humidity dry the airways.",
            "Stop immediately and use your inhaler if you start wheezing or feel tight-chested.",
        ],
        "Not advisable. Vigorous exercise like trail jogging greatly increases how much polluted air "
        "you breathe in, and with asthma at AQI 160 the risk of an attack is high. Postpone the "
        "Griffith Park jog until the AQI is below 100.",
        "If you must exercise outdoors, early morning (around 6:00-8:00) is the coolest time, before "
        "traffic and heat push ozone and particle levels up; otherwise wait for a day with better "
        "air quality.",
    ),
    226: health_reply(
        "AQI 220 is very unhealthy. PM2.5 at 60 µg/m³ is linked to raised blood pressure, irregular "
        "heart rhythms and heart attacks in people with heart disease, and the warm (29°C), very "
        "humid (80%) air makes the heart work harder. CO at 13 ppb is low and not the main concern.",
        [
            "Carry your heart and blood pressure medication, including any emergency medication.",
            "Wear a well-fitting N95/FFP2 mask the whole time you are outdoors.",
            "Keep the visit short, walk slowly and avoid carrying heavy bags.",
            "Take a car or taxi with the windows closed instead of walking through traffic.",
            "Stay hydrated and rest in shaded or air-conditioned spots.",
            "Seek medical help at once for chest pain, palpitations, dizziness or breathlessness.",
        ],
        "Not advisable today. A crowded market near heavy traffic adds exhaust exposure to already "
        "very unhealthy air, which is a real cardiovascular risk. Postpone the trip or shop online, "
        "and go once the AQI falls below 100.",
        "If the visit cannot wait, go late morning on a weekday (about 10:00-12:00), after the "
        "morning rush hour and before the evening crowds and traffic build up, and keep it under an "
        "hour.",
    ),
    227: health_reply(
        "Air quality is good (AQI 48; PM2.5 12 µg/m³, PM10 18 µg/m³, CO 1.2 ppb), so pollution "
        "itself is a low risk. The main issue is pollen: cherry blossom season overlaps with high "
        "tree and cedar pollen, and the 20 km/h wind spreads it, which can set off allergies and, "
        "through them, asthma.",
        [
            "Take your antihistamine or allergy medication before going out.",
            "Carry your reliever inhaler and use your preventer as prescribed.",
            "Wear a pollen mask and sunglasses to cut how much pollen you breathe in and get in your eyes.",
            "Warm up gradually and keep a comfortable pace.",
            "Shower and change clothes afterwards to remove pollen.",
        ],
        "Advisable. With good air quality a jog along the Sumida River is fine, provided your "
        "allergies and asthma are controlled. Cut it short if symptoms start.",
        "Early morning (about 6:00-8:00), when pollen counts are lower and the paths are less "
        "crowded; avoid midday to afternoon, when pollen peaks, and very windy days.",
    ),
    228: health_reply(
        "AQI 135 is unhealthy for sensitive groups. With COPD, PM2.5 at 45 µg/m³ and PM10 at "
        "60 µg/m³ can cause breathlessness and flare-ups. The heat (31°C), high humidity (75%) and "
        "light wind make breathing harder and increase dehydration, which also affects blood sugar "
        "control in diabetes. Street festivals add smoke from food stalls and dense crowds.",
        [
            "Carry your COPD inhalers and use your maintenance medication as prescribed.",
            (
                "Bring your glucose meter, diabetes medication and a fast-acting sugar snack, and check "
                "your blood sugar more often than usual."
            ),
            "Drink water regularly and limit alcohol and sugary drinks.",
            "Stay at the edges of the crowd, away from grills and smoke, and take regular rest breaks.",
            "Wear an N95/FFP2 mask in the densest areas.",
            "Have a companion who knows your conditions and leave if you feel breathless or unwell.",
        ],
        "Advisable only with care and for a limited time. The conditions are risky for COPD, so keep "
        "the visit short, avoid the most crowded and smoky spots, and skip it if your breathing is "
        "already worse than usual.",
        "Later in the evening (after about 19:00), once the day's heat has eased, leaving before the "
        "peak crowds late at night.",
    ),
    229: health_reply(
        "Air quality is good (AQI 45; PM2.5 12 µg/m³, PM10 18 µg/m³, CO 3 ppb) and poses little "
        "risk to your lungs. The main triggers are pollen in the gardens and cooling evening air "
        "(18°C, 65% humidity), which can irritate airways with chronic bronchitis.",
        [
            "Take your antihistamine before the concert and carry your inhaler.",
            "Bring a warm layer or blanket; temperatures drop after sunset.",
            "Choose a seat away from flowering beds and freshly cut lawns if you can.",
            "Wear sunglasses and avoid touching your eyes to reduce pollen irritation.",
        ],
        "Advisable. The air is clean and a seated concert is low exertion, so it is a good outing "
        "as long as pollen symptoms are under control.",
        "The evening concert itself is a good time: pollen counts are usually lower in the evening "
        "than at midday. Arrive shortly before the start rather than spending the whole afternoon "
        "in the gardens.",
    ),
    230: health_reply(
        "AQI 270 is very unhealthy. PM2.5 at 75 µg/m³ and PM10 at 110 µg/m³ are several times safe "
        "levels and are dangerous with COPD, likely causing breathlessness and flare-ups. The 36°C "
        "heat and dust at the plateau add strain, and mild anemia lowers oxygen delivery, so you "
        "may tire and feel short of breath sooner.",
        [
            "Carry your rescue and maintenance inhalers, and oxygen if it has been prescribed.",
            "Wear an N95/FFP2 mask outdoors, and protect your eyes from dust.",
            "Use an air-conditioned vehicle between sites and avoid walking long distances.",
            "Drink plenty of water, wear a hat and stay in shade as much as possible.",
            "Do not climb or walk on the sand; take photos from viewpoints reachable by car.",
            "Stop and get medical help for worsening breathlessness, chest pain or dizziness.",
        ],
        "Not advisable. A full day of sightseeing in very unhealthy air and heat is a serious risk "
        "with COPD and anemia. Postpone the visit to a day with better air quality.",
        "When you go, arrive at opening time (about 8:00) and leave by late morning, before the "
        "worst heat; choose a day when the AQI is below 100.",
    ),
    231: health_reply(
        "AQI 92 is moderate. PM2.5 at 28 µg/m³ is a minor concern for most people, and the strong "
        "25 km/h wind keeps pollutants moving. The more relevant risks are wind-blown pollen for "
        "your allergies and the steep climb raising blood pressure.",
        [
            "Take your blood pressure medication as usual and your antihistamine before setting out.",
            "Hike at a steady, moderate pace and rest on the steep sections and chains.",
            "Bring water, a windproof layer and a headlamp for the descent after sunset.",
            "Wear sunglasses to keep pollen and dust out of your eyes.",
            "Turn back if you get a headache, chest pain, dizziness or unusual breathlessness.",
        ],
        "Advisable with precautions. The air quality is acceptable and the hike is moderate, but "
        "pace yourself and turn back if the wind is too strong for the exposed upper section.",
        "Start about 1.5-2 hours before sunset so you reach the top unhurried, and pick a calmer day "
        "if possible to reduce pollen and wind exposure.",
    ),
    232: health_reply(
        "AQI 178 is unhealthy. PM2.5 at 65 µg/m³ and PM10 at 85 µg/m³ can worsen chronic "
        "bronchitis (coughing, mucus, breathlessness) and put extra strain on a diseased heart; the "
        "heat (34°C) and humidity (70%) add to that strain.",
        [
            "Carry your heart medication and your bronchitis inhalers.",
            "Wear a well-fitting N95/FFP2 mask throughout the visit.",
            "Keep the trip short, walk slowly and have someone help carry purchases.",
            "Travel by car with windows closed rather than walking along busy roads.",
            "Drink water and take breaks in shaded or air-conditioned shops.",
            "Seek medical help for chest pain, palpitations or severe breathlessness.",
        ],
        "Not advisable today. The bustling market adds traffic exhaust and crowding to unhealthy "
        "air, which is risky for both your heart and lungs. Postpone it if you can.",
        "If you must go, late morning on a weekday (about 10:00-12:00), after the morning rush and "
        "before the afternoon heat and evening crowds.",
    ),
    233: health_reply(
        "AQI 190 is unhealthy. PM2.5 at 65 µg/m³ and PM10 at 85 µg/m³ are likely to trigger asthma "
        "symptoms and allergy flare-ups, and jogging greatly increases the amount you breathe in. "
        "The very light 5 km/h wind and high humidity (82%) leave pollutants hanging near the ground.",
        [
            "Swap the jog for indoor exercise with filtered air today.",
            "Keep your reliever inhaler with you and take your preventer medication as prescribed.",
            "If you do go outside, walk instead of running and wear an N95/FFP2 mask.",
            "Take your allergy medication and shower after being outdoors.",
            "Stop at the first sign of wheezing or chest tightness.",
        ],
        "Not advisable. Running along Marine Drive in unhealthy air is a high risk for an asthma "
        "attack. Wait for a day with an AQI below 100.",
        "Not in the early morning on days like this: with little wind, pollution often stays trapped "
        "near the ground until the morning air warms and mixes. Choose a day with better air quality "
        "instead; on such a day, early morning is the coolest and most pleasant time to run.",
    ),
    234: health_reply(
        "Air quality is excellent (AQI 25; PM2.5 5 µg/m³, PM10 10 µg/m³, CO 1 ppb), so pollution is "
        "not a concern. The cold (7°C) and the 20 km/h wind matter more: cold can stiffen arthritic "
        "joints and raise blood pressure.",
        [
            "Dress in warm, windproof layers and keep your joints warm, especially hands and knees.",
            "Use trekking poles and sturdy, grippy boots on the muddy, uneven trail.",
            "Take your blood pressure medication as usual and go at a comfortable pace.",
            (
                "Limit each soak in the hot spring to about 15-20 minutes, get out slowly and drink water; "
                "heat lowers blood pressure and can cause dizziness."
            ),
            "Bring dry clothes to change into after the soak so you do not get chilled.",
        ],
        "Advisable. Clean air, a moderate hike and warm water that can ease joint stiffness make "
        "this a good activity with the precautions above.",
        "Late morning to early afternoon, when it is warmest and there is daylight for the whole "
        "hike and the return.",
    ),
}

# ----------------------------------------------------------------------------- tour planner

INTRO_CONCLUSION = {15: 1, 30: 1.5, 60: 2}
MINIMUM = {15: 1, 30: 3, 60: 5}
CATEGORIES = ("Architecture", "History", "Culture", "Culinary")


def _number(x: float):
    return int(x) if float(x).is_integer() else x


def planner(record: dict) -> tuple[str, str]:
    user = record["input"][-1]["content"]
    interests = ast.literal_eval(re.search(r"Interests[^:]*:\s*(\{.*?\})", user).group(1))
    duration = int(re.search(r"Duration:\s*(\d+)", user).group(1))
    edge = INTRO_CONCLUSION[duration]
    content = duration - 2 * edge
    floor = MINIMUM[duration]
    spare = content - 4 * floor
    total = sum(interests[c] for c in CATEGORIES)
    ideal = {c: floor + spare * interests[c] / total for c in CATEGORIES}
    alloc = {c: round(ideal[c] * 2) / 2 for c in CATEGORIES}
    # Fix rounding drift in half-minute steps, adjusting the categories rounded furthest.
    diff = round((content - sum(alloc.values())) * 2)
    order = sorted(CATEGORIES, key=lambda c: ideal[c] - alloc[c], reverse=diff > 0)
    for c in order[: abs(diff)]:
        alloc[c] += 0.5 if diff > 0 else -0.5
    ranked = sorted(CATEGORIES, key=lambda c: interests[c])
    assert sum(alloc.values()) == content
    assert all(alloc[a] < alloc[b] for a, b in itertools.pairwise(ranked))
    reply = {
        "introduction": _number(edge),
        "architecture": _number(alloc["Architecture"]),
        "history": _number(alloc["History"]),
        "culture": _number(alloc["Culture"]),
        "culinary": _number(alloc["Culinary"]),
        "conclusion": _number(edge),
    }
    basis = (
        f"{duration}-minute tour: intro/conclusion {edge} min each, {_number(content)} min of content, at "
        f"least {floor} min per category, the rest split by interest {interests}"
    )
    return json.dumps(reply, indent=2), basis


# ----------------------------------------------------------------------------- tic-tac-toe

LINES = [[(r, c) for c in range(3)] for r in range(3)] + [[(r, c) for r in range(3)] for c in range(3)]
LINES += [[(i, i) for i in range(3)], [(i, 2 - i) for i in range(3)]]


def winner(board) -> str | None:
    for line in LINES:
        marks = {board[r][c] for r, c in line}
        if len(marks) == 1 and marks != {" "}:
            return marks.pop()
    return None


def minimax(board, me: str, turn: str) -> int:
    win = winner(board)
    if win:
        return 10 if win == me else -10
    empty = [(r, c) for r in range(3) for c in range(3) if board[r][c] == " "]
    if not empty:
        return 0
    other = "O" if turn == "X" else "X"
    scores = []
    for r, c in empty:
        board[r][c] = turn
        score = minimax(board, me, other)
        board[r][c] = " "
        scores.append(score - 1 if score > 0 else score + 1 if score < 0 else 0)  # prefer faster wins
    return max(scores) if turn == me else min(scores)


def tictactoe(record: dict) -> tuple[str, str]:
    me = "X" if "Player X" in record["input"][0]["content"] else "O"
    user = record["input"][-1]["content"]
    board = ast.literal_eval(re.search(r"(\[\[.*?\]\])", user).group(1))
    moves = ast.literal_eval(re.search(r"Available valid moves \(row, col\):\s*(\[\[.*?\]\])", user).group(1))
    if winner(board):
        r, c = moves[0]
        return f"{r} {c}", f"board already won by {winner(board)}; any listed move is legal, chose {r} {c}"
    other = "O" if me == "X" else "X"
    best = None
    for r, c in moves:
        board[r][c] = me
        score = minimax(board, me, other)
        board[r][c] = " "
        if best is None or score > best[0]:
            best = (score, r, c)
    score, r, c = best
    outcome = "wins" if score > 0 else "draws at best" if score == 0 else "loses against perfect play"
    return f"{r} {c}", f"minimax over the listed moves: {r} {c} ({outcome})"


# ----------------------------------------------------------------------------- architecture advisor


def architecture(p: dict) -> str:
    """Assemble the schema in the prompt's key order from one project's choices."""
    reply = {
        "architecture_decision": {
            "pattern": p["pattern"],
            "rationale": p["rationale"],
            "trade_offs": {"advantage": p["advantages"], "disadvantage": p["disadvantages"]},
            "estimated_cost": {"implementation": p["cost"][0], "maintenance": p["cost"][1]},
        },
        "infrastructure_resources": [
            {"resource_type": t, "specifications": s, "scaling_policy": sp, "estimated_cost": cost}
            for t, s, sp, cost in p["resources"]
        ],
        "security_measures": [
            {
                "measure_type": m[0],
                "implementation_priority": m[1],
                "compliance_standards": m[2],
                "estimated_setup_time_days": m[3],
                "data_classification": m[4],
                "encryption_requirements": m[5],
                "access_control_policy": m[6],
                "audit_requirements": m[7],
            }
            for m in p["security"]
        ],
        "database_choice": p["database"],
        "ml_capabilities": [
            {
                "model_type": m[0],
                "training_frequency": m[1],
                "input_data_types": m[2],
                "performance_requirements": m[3],
                "hardware_requirements": m[4],
                "regulatory_constraints": m[5],
            }
            for m in p["ml"]
        ],
        "data_integrations": [
            {
                "integration_type": t,
                "data_format": f,
                "frequency": fr,
                "volume": v,
                "security_requirements": s,
            }
            for t, f, fr, v, s in p["integrations"]
        ],
        "performance_requirements": [
            {"metric_name": n, "target_value": t, "measurement_unit": u, "priority": pr}
            for n, t, u, pr in p["performance"]
        ],
        "audit_config": {
            "log_retention_period": p["audit"][0],
            "audit_events": p["audit"][1],
            "compliance_mapping": p["audit"][2],
        },
        "api_config": {
            "version": "v1",
            "auth_method": p["api"][0],
            "rate_limits": p["api"][1],
            "documentation_url": p["api"][2],
        },
        "error_handling": {
            "retry_policy": {
                "max_retries": "3",
                "backoff": "exponential, starting at 200 ms",
                "idempotency": "required for writes",
            },
            "fallback_strategies": p["fallbacks"],
            "notification_channels": p["channels"],
        },
        "estimated_team_size": p["team"],
        "critical_path_components": p["critical"],
        "risk_assessment": p["risks"],
        "maintenance_considerations": p["maintenance"],
        "compliance_requirements": p["compliance"],
        "data_retention_policy": p["retention"],
        "disaster_recovery": p["dr"],
        "interoperability_standards": p["interop"],
    }
    return json.dumps(reply, ensure_ascii=False, indent=2)


TLS = {"in_transit": "TLS 1.3", "at_rest": "AES-256 with KMS-managed keys"}

ARCHITECTURE = {
    359: {  # multi-vendor e-commerce, $250k / 6 months, JS + Python, PCI DSS + GDPR
        "pattern": "microservices",
        "rationale": "A small set of services (catalog/search, orders, payments, inventory, users) lets the payment path be isolated for PCI DSS scope reduction and lets search and checkout scale separately for holiday peaks, while staying within the team's Node.js and Python skills. Starting with a few coarse services on managed cloud services keeps the six-month, $250k plan realistic.",
        "advantages": [
            "Independent scaling of search and checkout during holiday peaks",
            "Payment service isolated to shrink PCI DSS scope",
            "Teams can work on vendor, catalog and order features in parallel",
        ],
        "disadvantages": [
            "More operational overhead than a monolith for a small team",
            "Distributed transactions between orders and inventory need careful design",
            "Higher observability and CI/CD setup cost up front",
        ],
        "cost": [210000.0, 6000.0],
        "resources": [
            (
                "Managed Kubernetes cluster (cloud free tier at launch)",
                {"nodes": "3 x 2 vCPU / 4 GB", "runtime": "Node.js 20, Python 3.12"},
                {
                    "type": "horizontal pod autoscaling",
                    "trigger": "CPU > 60% or p95 latency > 300 ms",
                    "max_nodes": "12 during holiday season",
                },
                900.0,
            ),
            (
                "Managed PostgreSQL",
                {"instance": "2 vCPU / 8 GB", "replicas": "1 read replica"},
                {"type": "vertical plus read replicas", "trigger": "CPU > 70%"},
                400.0,
            ),
            (
                "Search cluster (OpenSearch)",
                {"nodes": "2 x 4 GB"},
                {"type": "add data nodes", "trigger": "query latency > 200 ms"},
                300.0,
            ),
            (
                "CDN and object storage for product images",
                {"storage": "500 GB"},
                {"type": "pay as you go"},
                120.0,
            ),
        ],
        "security": [
            (
                "Tokenized payment processing via a PCI-certified gateway",
                5,
                ["pci_dss"],
                15,
                "confidential",
                {"card_data": "never stored; gateway tokens only", **TLS},
                {"buyer": ["checkout"], "seller": ["view payouts"], "admin": ["refunds", "reconciliation"]},
                ["Quarterly PCI DSS self-assessment (SAQ A)", "Log every payment and refund event"],
            ),
            (
                "GDPR consent and personal data protection",
                5,
                ["gdpr"],
                20,
                "personally_identifiable_information",
                TLS,
                {
                    "buyer": ["read own data", "export own data", "delete own account"],
                    "support": ["read customer profile"],
                    "admin": ["manage consent records"],
                },
                ["Consent change log", "Data subject request tracking", "Access logs for personal data"],
            ),
        ],
        "database": "hybrid",
        "ml": [
            (
                "Collaborative-filtering product recommender",
                "weekly",
                ["order history", "browsing events", "product attributes"],
                {"precision_at_10": 0.15, "p95_latency_ms": 100.0},
                {"training": "2 vCPU batch job", "serving": "cached results in Redis"},
                ["GDPR consent required for personalization", "Exclude users who opted out"],
            ),
        ],
        "integrations": [
            (
                "rest",
                "JSON",
                "real-time",
                "up to 50 payments per second at holiday peak",
                {"auth": "gateway API keys in a secrets manager", "webhooks": "signed and verified"},
            ),
            (
                "rest",
                "JSON",
                "real-time",
                "inventory updates from 1,000+ sellers",
                {"auth": "OAuth 2.0 client credentials"},
            ),
        ],
        "performance": [
            ("checkout p95 latency", 500.0, "ms", 5),
            ("search p95 latency", 200.0, "ms", 4),
            ("availability", 99.9, "percent", 5),
            ("peak concurrent users", 10000.0, "users", 4),
        ],
        "audit": [
            365,
            [
                "login",
                "payment",
                "refund",
                "consent change",
                "personal data export or deletion",
                "admin action",
            ],
            {
                "pci_dss": ["requirement 10: track and monitor access"],
                "gdpr": ["article 30 records of processing", "article 7 proof of consent"],
            },
        ],
        "api": [
            "OAuth 2.0 / OpenID Connect with JWT access tokens",
            {"buyer": "300", "seller": "600", "admin": "1200"},
            "https://developer.example-marketplace.com/docs",
        ],
        "fallbacks": [
            "Queue orders when the payment gateway is slow and confirm asynchronously",
            "Serve cached catalog pages if search is down",
            "Fall back to bestseller lists when recommendations fail",
        ],
        "channels": ["PagerDuty", "Slack #ops", "email to on-call"],
        "team": 6,
        "critical": ["payment service", "order service", "inventory sync", "authentication"],
        "risks": {
            "holiday traffic spikes": "load testing at 3x expected peak and autoscaling limits set in advance",
            "budget overrun": "managed services and phased scope, recommendations after launch",
            "PCI scope creep": "never handle raw card data; use hosted payment fields",
        },
        "maintenance": [
            "Monthly dependency and security patching",
            "Schema migrations through versioned scripts",
            "Quarterly cost review of cloud resources",
        ],
        "compliance": ["PCI DSS", "GDPR"],
        "retention": {
            "orders": "7 years for tax records",
            "payment tokens": "until card removed",
            "user profiles": "until account deletion plus 30 days",
            "logs": "1 year",
        },
        "dr": {
            "rpo": "15 minutes",
            "rto": "2 hours",
            "backups": "daily snapshots plus point-in-time recovery",
            "region": "standby in a second region",
        },
        "interop": ["REST/JSON with OpenAPI 3", "OAuth 2.0 / OpenID Connect", "Webhooks for order events"],
    },
    360: {  # healthcare appointments, $150k / 4 months, HIPAA, EHR integration
        "pattern": "layered",
        "rationale": "With four months and $150k, a well-structured layered application (UI, API, scheduling domain, data access) on a HIPAA-eligible cloud is the fastest safe option. It keeps PHI handling in one audited codebase and still scales to 100 clinics and 50,000 patients; integration with existing EHRs goes through a dedicated FHIR/HL7 adapter layer.",
        "advantages": [
            "Fast to build and test within four months",
            "Single place to enforce HIPAA controls and audit logging",
            "Simple deployment and operations for a small team",
        ],
        "disadvantages": [
            "Whole application scales together",
            "Large changes need full redeployment",
            "May need to split out notifications or integrations later",
        ],
        "cost": [130000.0, 4000.0],
        "resources": [
            (
                "HIPAA-eligible application servers (containers behind a load balancer)",
                {"instances": "2 x 2 vCPU / 4 GB", "zones": "2 availability zones"},
                {"type": "horizontal", "trigger": "CPU > 65%", "max_instances": "6"},
                450.0,
            ),
            (
                "Managed PostgreSQL with encryption at rest",
                {"instance": "2 vCPU / 8 GB", "multi_az": "true"},
                {"type": "vertical", "trigger": "storage > 70% or CPU > 70%"},
                500.0,
            ),
            (
                "Message queue for SMS/email reminders",
                {"service": "managed queue"},
                {"type": "on demand"},
                50.0,
            ),
        ],
        "security": [
            (
                "PHI encryption and secure communication",
                5,
                ["hipaa", "hitech"],
                10,
                "protected_health_information",
                TLS,
                {
                    "patient": ["read own records", "book appointments"],
                    "provider": ["read assigned patients", "manage schedule"],
                    "admin": ["manage clinics and users"],
                },
                [
                    "Access logs for every PHI read and write",
                    "Business associate agreements with all vendors",
                ],
            ),
            (
                "Role-based access control with MFA",
                5,
                ["hipaa"],
                7,
                "protected_health_information",
                {"sessions": "short-lived tokens, MFA for staff"},
                {
                    "provider": ["clinical data"],
                    "front_desk": ["schedule and demographics only"],
                    "admin": ["user management"],
                },
                ["Quarterly access reviews", "Automatic logoff after inactivity"],
            ),
        ],
        "database": "sql",
        "ml": [
            (
                "No-show risk prediction (gradient boosted trees)",
                "monthly",
                ["appointment history", "lead time", "reminder responses"],
                {"auc": 0.75},
                {"training": "4 vCPU batch job"},
                [
                    "Uses de-identified data for training under HIPAA",
                    "No automated decisions without staff review",
                ],
            ),
        ],
        "integrations": [
            (
                "fhir",
                "FHIR R4 JSON (Patient, Appointment, Schedule)",
                "real-time",
                "about 5,000 appointments per day at full scale",
                {"auth": "SMART on FHIR / OAuth 2.0", "transport": "TLS 1.3"},
            ),
            (
                "hl7",
                "HL7 v2 SIU scheduling messages",
                "near real-time",
                "for EHRs without FHIR support",
                {"transport": "VPN or MLLP over TLS"},
            ),
            (
                "rest",
                "JSON",
                "event-driven",
                "SMS/email reminders, about 10,000 per day",
                {"phi_minimization": "no diagnoses in reminder messages"},
            ),
        ],
        "performance": [
            ("booking API p95 latency", 400.0, "ms", 4),
            ("availability", 99.9, "percent", 5),
            ("reminder delivery within schedule", 99.0, "percent", 4),
        ],
        "audit": [
            2190,
            [
                "PHI access",
                "record update",
                "login and failed login",
                "appointment change",
                "permission change",
            ],
            {"hipaa": ["164.312(b) audit controls", "164.308 security management"]},
        ],
        "api": [
            "OAuth 2.0 with MFA for staff",
            {"patient": "60", "provider": "300", "integration": "1200"},
            "https://api.example-health.com/docs",
        ],
        "fallbacks": [
            "Queue EHR updates and retry when the EHR is unavailable",
            "Send reminders by email if SMS fails",
            "Read-only schedule view during database maintenance",
        ],
        "channels": ["PagerDuty", "email to IT on-call", "clinic admin dashboard alert"],
        "team": 5,
        "critical": [
            "EHR integration adapter",
            "scheduling engine",
            "authentication and RBAC",
            "audit logging",
        ],
        "risks": {
            "EHR compatibility": "start integration in month one with each EHR vendor's sandbox",
            "tight timeline": "limit v1 to booking, reminders and provider schedules",
            "PHI breach": "encryption, least privilege and regular access reviews",
        },
        "maintenance": [
            "Monthly security patches",
            "Annual HIPAA risk assessment",
            "Monitor EHR API version changes",
        ],
        "compliance": ["HIPAA", "HITECH"],
        "retention": {
            "medical and appointment records": "6 years minimum (per HIPAA documentation rules and state law)",
            "audit logs": "6 years",
            "reminder logs": "1 year",
        },
        "dr": {
            "rpo": "15 minutes",
            "rto": "4 hours",
            "backups": "encrypted daily backups with point-in-time recovery",
        },
        "interop": ["HL7 FHIR R4", "HL7 v2", "SMART on FHIR", "iCalendar for calendar sync"],
    },
    361: {  # video recommendations, open source, $100k / 5 months, 500k -> 1M users, GDPR
        "pattern": "event_driven",
        "rationale": "Viewing events stream in continuously and recommendations must update in near real time for 500k-1M users, so an event-driven design (event stream into feature updates and model scoring) fits best. It integrates with the existing streaming backend by consuming its events and exposing one low-latency recommendation API, using open-source tools to stay within $100k.",
        "advantages": [
            "Real-time updates from viewing events",
            "Decouples the recommender from the existing backend",
            "Each stage (ingest, features, serving) scales independently",
        ],
        "disadvantages": [
            "Event ordering and replay need care",
            "Harder to debug than request/response systems",
            "Requires running and monitoring a streaming platform",
        ],
        "cost": [95000.0, 5000.0],
        "resources": [
            (
                "Apache Kafka cluster",
                {"brokers": "3 x 4 vCPU / 16 GB"},
                {"type": "add partitions and brokers", "trigger": "consumer lag > 30 s"},
                900.0,
            ),
            (
                "Recommendation serving (containers)",
                {"instances": "4 x 4 vCPU / 8 GB"},
                {"type": "horizontal", "trigger": "p95 latency > 80 ms", "max_instances": "12"},
                700.0,
            ),
            ("Redis feature and result cache", {"memory": "32 GB"}, {"type": "cluster sharding"}, 300.0),
            (
                "Batch training cluster (Spark)",
                {"workers": "4 x 8 vCPU / 32 GB, on demand"},
                {"type": "scheduled spin-up"},
                400.0,
            ),
        ],
        "security": [
            (
                "Pseudonymization of user identifiers",
                5,
                ["gdpr"],
                10,
                "personally_identifiable_information",
                {"user_ids": "salted hashing before analytics", **TLS},
                {
                    "data_scientist": ["read pseudonymized events"],
                    "service": ["write events"],
                    "admin": ["manage keys"],
                },
                ["Log access to identifiable data", "DPIA for profiling"],
            ),
            (
                "Consent management for personalization",
                5,
                ["gdpr"],
                7,
                "personally_identifiable_information",
                TLS,
                {"user": ["opt in or out of personalization"], "service": ["read consent status"]},
                ["Consent change history"],
            ),
        ],
        "database": "nosql",
        "ml": [
            (
                "Two-tower retrieval model plus gradient boosted re-ranker",
                "daily",
                ["viewing history", "ratings", "content tags", "session context"],
                {"recall_at_50": 0.3, "p95_latency_ms": 80.0},
                {"training": "1 GPU (on demand) or Spark CPU cluster", "serving": "CPU with ANN index"},
                ["Only users who consented to personalization", "Right to erasure removes user embeddings"],
            ),
            (
                "Item-item collaborative filtering for cold start",
                "weekly",
                ["co-viewing counts", "content metadata"],
                {"coverage": 0.95},
                {"training": "Spark batch"},
                ["Uses aggregated data only"],
            ),
        ],
        "integrations": [
            (
                "custom",
                "Avro events on Kafka",
                "streaming",
                "about 50 million events per day",
                {"auth": "mTLS between services"},
            ),
            (
                "rest",
                "JSON",
                "real-time",
                "about 2,000 requests per second at peak",
                {"auth": "service tokens"},
            ),
        ],
        "performance": [
            ("recommendation API p95 latency", 80.0, "ms", 5),
            ("event-to-update freshness", 60.0, "seconds", 4),
            ("availability", 99.9, "percent", 4),
            ("peak throughput", 2000.0, "requests per second", 5),
        ],
        "audit": [
            365,
            ["consent change", "erasure request", "model deployment", "access to identifiable data"],
            {"gdpr": ["article 7 consent records", "article 17 erasure", "article 35 DPIA"]},
        ],
        "api": [
            "OAuth 2.0 service tokens from the existing backend",
            {"backend_service": "120000", "internal_tools": "600"},
            "https://internal.example-stream.com/recs/docs",
        ],
        "fallbacks": [
            "Serve popular-in-region lists if the model is unavailable",
            "Use cached recommendations for up to 24 hours",
            "Degrade to item-item results if real-time features lag",
        ],
        "channels": ["Grafana alerts to Slack", "PagerDuty for serving outages"],
        "team": 5,
        "critical": ["event ingestion pipeline", "feature store", "serving API", "consent filtering"],
        "risks": {
            "latency at 1M users": "precomputed candidates and caching",
            "budget limits": "open-source stack and on-demand training compute",
            "GDPR profiling": "consent gating and DPIA",
        },
        "maintenance": [
            "Monitor model drift and recommendation quality weekly",
            "Upgrade Kafka and Spark on a regular schedule",
            "Retrain thresholds reviewed quarterly",
        ],
        "compliance": ["GDPR"],
        "retention": {
            "raw viewing events": "13 months",
            "aggregated features": "24 months",
            "consent records": "as long as the account exists plus 3 years",
        },
        "dr": {
            "rpo": "1 hour",
            "rto": "1 hour",
            "strategy": "replicated Kafka topics and model artifacts in object storage; stateless serving redeployed from images",
        },
        "interop": ["REST/JSON with OpenAPI 3", "Apache Avro schemas with a schema registry", "OAuth 2.0"],
    },
    362: {  # smart agriculture, $200k / 6 months, low-cost IoT, limited connectivity, ISO 27001
        "pattern": "event_driven",
        "rationale": "Sensors report intermittently from areas with poor connectivity, so an event-driven design with edge buffering (MQTT gateways that store and forward) fits best. Readings, satellite results and irrigation commands flow as events into time-series storage and analytics, built on open-source components to stay within $200k.",
        "advantages": [
            "Tolerates intermittent connectivity through store-and-forward",
            "Handles bursts of sensor data efficiently",
            "Irrigation commands and alerts react to events in near real time",
        ],
        "disadvantages": [
            "Eventual consistency between field and cloud",
            "Edge gateways add hardware to maintain",
            "Event schemas must be versioned carefully",
        ],
        "cost": [185000.0, 5500.0],
        "resources": [
            (
                "MQTT broker cluster (EMQX open source)",
                {"nodes": "2 x 2 vCPU / 4 GB"},
                {"type": "add nodes", "trigger": "connections > 50,000"},
                250.0,
            ),
            (
                "Time-series database (TimescaleDB)",
                {"instance": "4 vCPU / 16 GB", "storage": "1 TB"},
                {"type": "vertical then sharding", "trigger": "storage > 70%"},
                500.0,
            ),
            (
                "Edge gateways at farm clusters",
                {"hardware": "low-cost ARM gateway with LoRaWAN", "buffer": "7 days local storage"},
                {"type": "one per farm cluster"},
                60.0,
            ),
            (
                "Batch processing for satellite imagery",
                {"workers": "on-demand 8 vCPU"},
                {"type": "scheduled"},
                300.0,
            ),
        ],
        "security": [
            (
                "Device identity and encrypted telemetry",
                5,
                ["iso27001"],
                20,
                "confidential",
                {"device_to_cloud": "MQTT over TLS with per-device certificates", "at_rest": "AES-256"},
                {
                    "device": ["publish own telemetry"],
                    "farmer": ["read own farm data", "control own irrigation"],
                    "agronomist": ["read assigned farms"],
                },
                ["Certificate rotation log", "Command audit trail for irrigation"],
            ),
            (
                "ISO 27001 information security management",
                4,
                ["iso27001"],
                30,
                "confidential",
                TLS,
                {"admin": ["manage users and devices"], "support": ["read device health"]},
                ["Annual internal audit", "Risk register and treatment plan"],
            ),
        ],
        "database": "time_series",
        "ml": [
            (
                "Crop health classifier on satellite NDVI imagery (CNN)",
                "monthly",
                ["satellite imagery", "NDVI indices", "field boundaries"],
                {"accuracy": 0.85},
                {"training": "1 GPU on demand", "inference": "CPU batch"},
                ["Farm data used only with the farmer's consent"],
            ),
            (
                "Soil moisture forecasting for irrigation (gradient boosted trees)",
                "weekly",
                ["soil moisture readings", "weather forecasts"],
                {"mae_percent": 5.0},
                {"training": "4 vCPU batch"},
                ["Respect regional data residency rules"],
            ),
        ],
        "integrations": [
            (
                "custom",
                "MQTT JSON payloads",
                "every 15 minutes per sensor, buffered offline",
                "about 2 million readings per day at full scale",
                {"auth": "X.509 device certificates"},
            ),
            (
                "rest",
                "GeoTIFF imagery and JSON metadata",
                "every 5 days per region",
                "about 50 GB per month",
                {"auth": "API key in a secrets manager"},
            ),
            ("rest", "JSON", "hourly", "weather forecasts for all regions", {"transport": "TLS 1.3"}),
        ],
        "performance": [
            ("platform uptime", 99.5, "percent", 5),
            ("sensor data ingestion delay when online", 60.0, "seconds", 4),
            ("irrigation command delivery", 30.0, "seconds", 5),
            ("mobile dashboard load on 3G", 3.0, "seconds", 4),
        ],
        "audit": [
            365,
            ["irrigation command", "device registration", "data export", "user login", "permission change"],
            {"iso27001": ["A.8.15 logging", "A.5.15 access control"]},
        ],
        "api": [
            "OAuth 2.0 for apps, X.509 certificates for devices",
            {"farmer_app": "120", "partner": "600"},
            "https://api.example-agri.com/docs",
        ],
        "fallbacks": [
            "Gateways buffer readings and send when connectivity returns",
            "Local irrigation schedules run if the cloud is unreachable",
            "SMS alerts when the mobile app cannot connect",
        ],
        "channels": ["SMS", "mobile push notification", "email to support team"],
        "team": 6,
        "critical": ["edge gateway firmware", "MQTT ingestion", "irrigation control service", "mobile app"],
        "risks": {
            "poor connectivity": "store-and-forward gateways and offline-capable app",
            "low-cost device failures": "health monitoring and easy replacement",
            "budget": "open-source components and phased regional rollout",
        },
        "maintenance": [
            "Over-the-air firmware updates for gateways",
            "Rotate device certificates yearly",
            "Downsample old telemetry to control storage growth",
        ],
        "compliance": ["ISO 27001"],
        "retention": {
            "raw sensor readings": "2 years, then hourly aggregates for 10 years",
            "satellite analyses": "5 years",
            "irrigation command logs": "3 years",
        },
        "dr": {"rpo": "1 hour", "rto": "4 hours", "edge_buffer": "7 days of local readings on each gateway"},
        "interop": ["MQTT 3.1.1/5", "LoRaWAN", "OGC GeoTIFF", "REST/JSON with OpenAPI 3"],
    },
    363: {  # VR emergency-responder training, $300k / 8 months, offline, NIST
        "pattern": "layered",
        "rationale": "The simulator must run offline at remote centers, so most logic sits in a layered client-server design deployed per training center (VR clients, local session server, local data layer), with a small central service that syncs scenarios and analytics when a connection is available. This keeps multi-user latency low on the local network and supports NIST-aligned controls in both places.",
        "advantages": [
            "Works fully offline at each training center",
            "Low latency for multi-user sessions on the local network",
            "Clear separation between VR content, session logic and data",
        ],
        "disadvantages": [
            "Many local deployments to update and support",
            "Data sync conflicts between centers and the central service",
            "Local hardware costs per center",
        ],
        "cost": [270000.0, 8000.0],
        "resources": [
            (
                "Local session server per training center",
                {"hardware": "8-core CPU, 32 GB RAM, RTX-class GPU", "network": "Wi-Fi 6 / gigabit LAN"},
                {"type": "add servers per center as trainee load grows"},
                2500.0,
            ),
            (
                "Central sync and analytics service (cloud)",
                {"instances": "2 x 2 vCPU / 8 GB"},
                {"type": "horizontal", "trigger": "CPU > 70%"},
                400.0,
            ),
            ("Central PostgreSQL", {"instance": "2 vCPU / 8 GB"}, {"type": "vertical"}, 250.0),
        ],
        "security": [
            (
                "Encryption and access control for trainee data",
                5,
                ["iso27001"],
                15,
                "personally_identifiable_information",
                {"local_storage": "full-disk encryption", **TLS},
                {
                    "trainee": ["view own results"],
                    "instructor": ["run scenarios", "view trainee analytics"],
                    "admin": ["manage scenarios and users"],
                },
                ["Log access to trainee records", "NIST SP 800-53 AC and AU controls"],
            ),
            (
                "Integrity protection for training scenarios",
                4,
                ["iso27001"],
                10,
                "confidential",
                {"scenario_packages": "signed and verified before install"},
                {"content_author": ["publish scenarios"], "instructor": ["load approved scenarios"]},
                ["Scenario change history"],
            ),
        ],
        "database": "hybrid",
        "ml": [
            (
                "Stress-level classifier from wearable biometrics",
                "quarterly",
                ["heart rate", "heart rate variability", "skin conductance"],
                {"f1": 0.8},
                {"training": "1 GPU", "inference": "on the local session server"},
                ["Biometric data used only for training feedback, with trainee consent"],
            ),
        ],
        "integrations": [
            (
                "custom",
                "binary streams over BLE from wearables",
                "real-time during sessions",
                "about 10 readings per second per trainee",
                {"pairing": "authenticated BLE pairing"},
            ),
            (
                "rest",
                "JSON",
                "when online, at least daily",
                "session results and scenario updates",
                {"auth": "mutual TLS between center and cloud"},
            ),
        ],
        "performance": [
            ("multi-user motion-to-photon latency", 20.0, "ms", 5),
            ("frame rate", 90.0, "frames per second", 5),
            ("session sync to central service", 24.0, "hours", 3),
        ],
        "audit": [
            730,
            ["login", "scenario install", "results export", "permission change"],
            {"nist_800_53": ["AU-2 event logging", "AC-2 account management"]},
        ],
        "api": [
            "OAuth 2.0 for central service, mutual TLS between sites",
            {"training_center": "600", "agency_reporting": "120"},
            "https://api.example-vrtraining.com/docs",
        ],
        "fallbacks": [
            "Run entirely on the local server when offline",
            "Queue results for sync",
            "Single-user mode if multi-user networking fails",
        ],
        "channels": ["email to center administrators", "central dashboard alerts"],
        "team": 8,
        "critical": [
            "VR scenario engine",
            "multi-user session server",
            "offline sync",
            "biometric integration",
        ],
        "risks": {
            "VR performance on varied headsets": "target OpenXR and test on supported headsets early",
            "offline sync conflicts": "last-writer-wins for results, versioned scenarios",
            "curriculum fit": "co-design scenarios with partner agencies",
        },
        "maintenance": [
            "Quarterly scenario content updates",
            "Remote update tool for local servers",
            "Headset firmware compatibility testing",
        ],
        "compliance": ["NIST Cybersecurity Framework", "NIST SP 800-53 (selected controls)"],
        "retention": {
            "trainee results": "5 years for certification records",
            "biometric raw data": "90 days, then aggregates only",
            "logs": "2 years",
        },
        "dr": {
            "rpo": "24 hours for local centers, 1 hour for central",
            "rto": "4 hours",
            "backups": "nightly local backups and replicated cloud backups",
        },
        "interop": ["OpenXR", "Bluetooth LE Heart Rate Profile", "xAPI for training records", "REST/JSON"],
    },
    364: {  # online coding platform, $300k / 8 months, AWS, React + Node, FERPA
        "pattern": "microservices",
        "rationale": "Code execution has very different scaling and isolation needs from the rest of the platform, so it runs as its own sandboxed service, alongside services for courses, grading, forums and live sessions. This fits the team's React and Node.js skills on existing AWS resources and lets the platform autoscale during semesters.",
        "advantages": [
            "Code execution isolated for security and scaled on its own",
            "Autoscaling for semester peaks",
            "Features like forums and grading can ship independently",
        ],
        "disadvantages": [
            "More services to operate",
            "Cross-service data consistency for progress tracking",
            "Higher initial CI/CD effort",
        ],
        "cost": [260000.0, 7000.0],
        "resources": [
            (
                "Sandboxed code runners on AWS Fargate",
                {
                    "task_size": "0.5 vCPU / 1 GB per run",
                    "isolation": "gVisor/firecracker sandbox, no network",
                },
                {"type": "queue-based autoscaling", "trigger": "queue depth > 50"},
                1200.0,
            ),
            (
                "Application services on Amazon ECS",
                {"tasks": "4 x 1 vCPU / 2 GB"},
                {"type": "horizontal", "trigger": "CPU > 60%"},
                500.0,
            ),
            (
                "Amazon RDS PostgreSQL",
                {"instance": "db.m6g.large", "multi_az": "true"},
                {"type": "read replicas"},
                400.0,
            ),
            (
                "Amazon ElastiCache Redis for sessions",
                {"node": "cache.t4g.medium"},
                {"type": "cluster mode"},
                120.0,
            ),
        ],
        "security": [
            (
                "FERPA student record protection",
                5,
                ["iso27001"],
                15,
                "personally_identifiable_information",
                TLS,
                {
                    "student": ["read own progress"],
                    "instructor": ["read enrolled students' progress", "grade"],
                    "admin": ["manage courses and users"],
                },
                ["Log access to student records", "Annual FERPA training for staff"],
            ),
            (
                "Sandboxing of untrusted code",
                5,
                ["soc2"],
                10,
                "confidential",
                {"runner_isolation": "no network, CPU and memory limits, ephemeral filesystem"},
                {"runner_service": ["execute submissions"]},
                ["Log sandbox escapes and resource limit hits"],
            ),
        ],
        "database": "hybrid",
        "ml": [
            (
                "Hint recommender based on common error patterns",
                "monthly",
                ["code submissions", "test results", "error messages"],
                {"helpful_hint_rate": 0.6},
                {"training": "4 vCPU batch"},
                ["De-identified submissions only, per FERPA"],
            ),
        ],
        "integrations": [
            (
                "rest",
                "JSON",
                "real-time",
                "live session scheduling with the video conferencing provider",
                {"auth": "OAuth 2.0"},
            ),
            (
                "rest",
                "LTI 1.3 messages",
                "on demand",
                "course launches from partner LMSs",
                {"auth": "LTI 1.3 signed JWTs"},
            ),
        ],
        "performance": [
            ("code execution p95 latency", 2000.0, "ms", 5),
            ("page load time", 2.0, "seconds", 4),
            ("availability", 99.9, "percent", 5),
            ("concurrent code runs", 1000.0, "runs", 4),
        ],
        "audit": [
            1095,
            ["grade change", "student record access", "login", "permission change"],
            {"ferpa": ["record of disclosures", "access limited to legitimate educational interest"]},
        ],
        "api": [
            "OAuth 2.0 / OpenID Connect with JWT",
            {"student": "120", "instructor": "300", "partner": "600"},
            "https://api.example-codelearn.com/docs",
        ],
        "fallbacks": [
            "Queue code runs during spikes and show progress",
            "Recorded sessions if live video fails",
            "Autosave editor state to local storage",
        ],
        "channels": ["Amazon SNS to on-call email", "Slack #platform-alerts"],
        "team": 7,
        "critical": ["code execution sandbox", "autograder", "authentication", "session persistence"],
        "risks": {
            "sandbox escape": "hardened runtime, no network, regular penetration tests",
            "semester traffic spikes": "load tests and autoscaling",
            "beta deadline at month six": "prioritize core exercises and grading first",
        },
        "maintenance": [
            "Update language runtimes in the sandbox images",
            "Monthly security patches",
            "Review autoscaling and AWS costs each semester",
        ],
        "compliance": ["FERPA"],
        "retention": {
            "student progress and grades": "5 years after last activity",
            "code submissions": "2 years",
            "logs": "3 years",
        },
        "dr": {
            "rpo": "15 minutes",
            "rto": "2 hours",
            "backups": "RDS automated backups with point-in-time recovery",
        },
        "interop": ["LTI 1.3", "OpenID Connect", "REST/JSON with OpenAPI 3"],
    },
    365: {  # Hyperledger Fabric supply chain, $500k / 12 months, Java + Go, ISO 27001 + GDPR
        "pattern": "microservices",
        "rationale": "A permissioned Hyperledger Fabric network provides the shared ledger, with Go chaincode for smart contracts, surrounded by Java microservices for supplier portals, ERP integration and analytics. Services match the team's Java and Go experience and can be rolled out region by region every three months.",
        "advantages": [
            "Private ledger gives a tamper-evident audit trail",
            "Phased regional rollout",
            "ERP integration isolated in its own services",
        ],
        "disadvantages": [
            "Fabric network operations are complex",
            "Lower throughput than a central database",
            "Personal data cannot be stored on-chain because of GDPR erasure rights",
        ],
        "cost": [450000.0, 12000.0],
        "resources": [
            (
                "Hyperledger Fabric peers and ordering service (Kubernetes)",
                {"orderers": "3 Raft nodes", "peers": "2 per organisation"},
                {"type": "add peers per new region"},
                3000.0,
            ),
            (
                "Java microservices on Kubernetes",
                {"pods": "6 x 1 vCPU / 2 GB"},
                {"type": "horizontal", "trigger": "CPU > 65%"},
                900.0,
            ),
            (
                "Off-chain PostgreSQL for personal and bulk data",
                {"instance": "4 vCPU / 16 GB"},
                {"type": "read replicas"},
                600.0,
            ),
        ],
        "security": [
            (
                "Permissioned identity with Fabric CAs",
                5,
                ["iso27001"],
                20,
                "confidential",
                {"identities": "X.509 certificates per organisation", **TLS},
                {
                    "supplier": ["submit shipment events"],
                    "manufacturer": ["verify provenance"],
                    "auditor": ["read ledger"],
                },
                ["Certificate issuance and revocation log"],
            ),
            (
                "GDPR-compliant handling of personal data",
                5,
                ["gdpr", "iso27001"],
                15,
                "personally_identifiable_information",
                {"on_chain": "hashes only", "off_chain": "AES-256"},
                {"data_protection_officer": ["handle erasure requests"]},
                ["Erasure request log", "Records of processing"],
            ),
        ],
        "database": "hybrid",
        "ml": [
            (
                "Anomaly detection for counterfeit or irregular shipments",
                "monthly",
                ["shipment events", "routes", "timing"],
                {"precision": 0.8},
                {"training": "8 vCPU batch"},
                ["No personal data in model features"],
            ),
        ],
        "integrations": [
            (
                "rest",
                "JSON",
                "near real-time",
                "events from 1,000 to 20,000 partners",
                {"auth": "OAuth 2.0 client credentials", "transport": "TLS 1.3"},
            ),
            (
                "soap",
                "XML (SAP and Oracle ERP connectors)",
                "hourly batches",
                "purchase orders and invoices",
                {"transport": "TLS with IP allow lists"},
            ),
        ],
        "performance": [
            ("ledger transaction finality", 5.0, "seconds", 4),
            ("throughput", 200.0, "transactions per second", 4),
            ("availability", 99.9, "percent", 5),
        ],
        "audit": [
            2555,
            ["ledger transaction", "smart contract deployment", "certificate issuance", "data export"],
            {
                "iso27001": ["A.8.15 logging", "A.5.33 protection of records"],
                "gdpr": ["article 30 records of processing"],
            },
        ],
        "api": [
            "OAuth 2.0 plus Fabric X.509 identities",
            {"supplier": "300", "enterprise_erp": "1200"},
            "https://api.example-chain.com/docs",
        ],
        "fallbacks": [
            "Queue partner submissions when the ordering service is unavailable",
            "Batch ERP sync retries",
            "Read-only provenance queries from off-chain index",
        ],
        "channels": ["PagerDuty", "email to network operators"],
        "team": 9,
        "critical": [
            "Fabric network setup",
            "chaincode for traceability and settlements",
            "ERP connectors",
            "supplier portal",
        ],
        "risks": {
            "cross-border regulations": "regional data placement and customs rules in chaincode",
            "network operations complexity": "managed Kubernetes and automation",
            "partner onboarding": "simple portal and phased rollout",
        },
        "maintenance": [
            "Chaincode version upgrades through governance",
            "Certificate rotation",
            "Fabric version upgrades yearly",
        ],
        "compliance": ["ISO/IEC 27001", "GDPR", "regional customs and trade regulations"],
        "retention": {
            "ledger records": "permanent (hashes only)",
            "off-chain personal data": "deleted on request or after contract end",
            "trade documents": "per regional customs rules, typically 5-10 years",
        },
        "dr": {
            "rpo": "0 for ledger (replicated across peers)",
            "rto": "4 hours",
            "backups": "daily off-chain database backups",
        },
        "interop": ["GS1 EPCIS 2.0", "REST/JSON", "EDI for ERP", "Hyperledger Fabric SDKs"],
    },
    366: {  # adaptive learning, $500k / 12 months, Moodle/Blackboard, WCAG 2.1, FERPA
        "pattern": "microservices",
        "rationale": "The adaptive engine, content delivery, assessments, analytics and LMS integration have different scaling patterns, especially around exam seasons, so separate services are justified. Open-source ML frameworks power the adaptive engine, and an LTI integration service connects to Moodle and Blackboard.",
        "advantages": [
            "Scale assessments independently during exam season",
            "Adaptive engine can evolve without touching the LMS integration",
            "Clear boundaries for FERPA-sensitive data",
        ],
        "disadvantages": [
            "Operational complexity",
            "Consistency of student progress across services",
            "Higher upfront infrastructure work",
        ],
        "cost": [440000.0, 10000.0],
        "resources": [
            (
                "Kubernetes cluster for services",
                {"nodes": "4 x 4 vCPU / 16 GB"},
                {
                    "type": "cluster autoscaling",
                    "trigger": "pending pods or CPU > 60%",
                    "max_nodes": "16 in exam season",
                },
                1500.0,
            ),
            (
                "Managed PostgreSQL",
                {"instance": "4 vCPU / 16 GB", "replicas": "2"},
                {"type": "read replicas"},
                700.0,
            ),
            ("Video and media CDN", {"storage": "2 TB"}, {"type": "pay as you go"}, 400.0),
        ],
        "security": [
            (
                "FERPA protection of student records",
                5,
                ["iso27001"],
                20,
                "personally_identifiable_information",
                {"end_to_end": "TLS 1.3 everywhere", "at_rest": "AES-256"},
                {
                    "student": ["view own progress"],
                    "teacher": ["view own classes"],
                    "school_admin": ["manage school users"],
                },
                ["Access logs for student records", "Disclosure records"],
            ),
            (
                "Accessibility and secure authentication via school SSO",
                4,
                ["soc2"],
                10,
                "personally_identifiable_information",
                {"sso": "SAML 2.0 / OIDC"},
                {"student": ["sign in via school SSO"]},
                ["Login audit"],
            ),
        ],
        "database": "hybrid",
        "ml": [
            (
                "Knowledge tracing model (Bayesian / deep knowledge tracing)",
                "weekly",
                ["quiz responses", "time on task", "content interactions"],
                {"next_question_accuracy_auc": 0.78},
                {"training": "1 GPU on demand"},
                ["FERPA: data used only for educational purposes", "No sale of student data"],
            ),
            (
                "Content recommender for next activity",
                "daily",
                ["mastery estimates", "content metadata"],
                {"engagement_lift_percent": 10.0},
                {"serving": "CPU"},
                ["Teachers can override recommendations"],
            ),
        ],
        "integrations": [
            (
                "rest",
                "LTI 1.3 and LTI Advantage (grades, roster)",
                "real-time",
                "200,000 students at full scale",
                {"auth": "LTI 1.3 signed JWTs"},
            ),
            (
                "custom",
                "xAPI statements",
                "near real-time",
                "about 5 million learning events per day",
                {"transport": "TLS 1.3"},
            ),
        ],
        "performance": [
            ("availability during exam season", 99.95, "percent", 5),
            ("page load time", 2.0, "seconds", 4),
            ("assessment submission latency", 500.0, "ms", 5),
        ],
        "audit": [
            1825,
            ["grade change", "student record access", "data export", "permission change"],
            {"ferpa": ["record of disclosures"], "wcag_2_1": ["accessibility audit before each release"]},
        ],
        "api": [
            "OAuth 2.0 / OIDC via school SSO",
            {"student": "120", "teacher": "300", "lms_integration": "3000"},
            "https://api.example-adaptive.com/docs",
        ],
        "fallbacks": [
            "Fixed learning path if the adaptive engine is unavailable",
            "Queue grade sync to the LMS and retry",
            "Offline-capable quiz client that syncs later",
        ],
        "channels": ["PagerDuty", "status page for schools", "email to school administrators"],
        "team": 9,
        "critical": [
            "adaptive engine",
            "LMS integration (Moodle, Blackboard)",
            "assessment service",
            "accessibility compliance",
        ],
        "risks": {
            "exam season load": "load testing and pre-scaled capacity",
            "LMS differences": "LTI Advantage certification testing with both LMSs",
            "algorithmic bias": "regular fairness review of recommendations",
        },
        "maintenance": [
            "Accessibility regression tests each release",
            "Model retraining and evaluation",
            "LMS API version tracking",
        ],
        "compliance": ["FERPA", "WCAG 2.1 AA"],
        "retention": {
            "student records": "per district policy, default 5 years after leaving",
            "learning events": "3 years",
            "logs": "5 years",
        },
        "dr": {
            "rpo": "15 minutes",
            "rto": "1 hour",
            "strategy": "multi-AZ databases and replicated object storage",
        },
        "interop": ["IMS LTI 1.3 / LTI Advantage", "xAPI", "OneRoster", "WCAG 2.1"],
    },
    367: {  # blockchain + IoT supply chain, $400k / 9 months, legacy ERP, GDPR + ISO 27001
        "pattern": "event_driven",
        "rationale": "Shipment tracking combines IoT sensor streams (temperature, humidity) with blockchain transaction logging, so an event-driven design is the natural fit: IoT and ERP events flow through a broker, are validated, and the relevant ones are committed to a Hyperledger Fabric ledger. This keeps throughput high, adds real-time updates and plugs into legacy ERPs through connectors without disrupting them.",
        "advantages": [
            "Handles high-volume IoT telemetry and ledger writes separately",
            "Real-time shipment updates",
            "Legacy ERPs integrate through connectors without changes",
        ],
        "disadvantages": [
            "Eventual consistency between ledger and dashboards",
            "Fabric operations complexity",
            "Event schema governance across many partners",
        ],
        "cost": [360000.0, 10000.0],
        "resources": [
            (
                "Hyperledger Fabric network",
                {"orderers": "3 Raft nodes", "peers": "2 per member organisation"},
                {"type": "add peers per member", "trigger": "new organisations onboarded"},
                2500.0,
            ),
            (
                "Kafka event broker",
                {"brokers": "3 x 4 vCPU / 16 GB"},
                {"type": "partitions and brokers", "trigger": "lag > 60 s"},
                900.0,
            ),
            (
                "Time-series store for sensor data",
                {"instance": "4 vCPU / 16 GB"},
                {"type": "vertical then sharding"},
                500.0,
            ),
        ],
        "security": [
            (
                "Tamper-proof ledger access controls",
                5,
                ["iso27001"],
                20,
                "confidential",
                {"ledger": "endorsement policies requiring multiple organisations", **TLS},
                {
                    "manufacturer": ["write shipment events"],
                    "distributor": ["write handover events"],
                    "auditor": ["read only"],
                },
                ["Endorsement and commit logs", "Smart contract change approvals"],
            ),
            (
                "GDPR handling for personal shipment data",
                5,
                ["gdpr"],
                10,
                "personally_identifiable_information",
                {"on_chain": "pseudonymous references only", "off_chain": "AES-256"},
                {"logistics_staff": ["read delivery contact details"]},
                ["Erasure request log"],
            ),
        ],
        "database": "hybrid",
        "ml": [
            (
                "Cold-chain excursion prediction",
                "weekly",
                ["temperature and humidity streams", "route data"],
                {"recall": 0.9},
                {"training": "4 vCPU batch"},
                ["No personal data in features"],
            ),
        ],
        "integrations": [
            (
                "custom",
                "MQTT JSON from IoT loggers",
                "every 5 minutes per shipment",
                "about 3 million readings per day at full scale",
                {"auth": "device certificates"},
            ),
            (
                "soap",
                "XML/EDI from legacy ERPs",
                "hourly",
                "purchase orders and shipment notices",
                {"transport": "VPN or TLS"},
            ),
            ("rest", "JSON", "real-time", "up to 1 million monthly transactions", {"auth": "OAuth 2.0"}),
        ],
        "performance": [
            ("ledger throughput", 400.0, "transactions per second", 5),
            ("shipment status update latency", 5.0, "seconds", 4),
            ("availability", 99.9, "percent", 5),
        ],
        "audit": [
            2555,
            ["ledger commit", "smart contract upgrade", "sensor excursion alert", "data access"],
            {"iso27001": ["A.8.15 logging"], "gdpr": ["article 30 records of processing"]},
        ],
        "api": [
            "OAuth 2.0 plus Fabric identities",
            {"partner": "600", "erp_connector": "3000"},
            "https://api.example-trace.com/docs",
        ],
        "fallbacks": [
            "Buffer events in Kafka during ledger maintenance",
            "Retry ERP sync with dead-letter queue",
            "Alert by SMS if dashboards are unavailable",
        ],
        "channels": ["PagerDuty", "email", "SMS for cold-chain excursions"],
        "team": 8,
        "critical": ["Fabric network and chaincode", "IoT ingestion", "ERP connectors", "event broker"],
        "risks": {
            "throughput growth to 1M transactions per month": "batch commits and efficient Raft ordering",
            "legacy ERP disruption": "read-only connectors first, phased write-back",
            "IoT device diversity": "gateway translation layer",
        },
        "maintenance": [
            "Chaincode upgrades via governance votes",
            "Kafka and Fabric version upgrades",
            "Device firmware management",
        ],
        "compliance": ["GDPR", "ISO 27001"],
        "retention": {
            "ledger": "permanent",
            "sensor data": "3 years, longer for pharmaceuticals where required",
            "personal data": "until delivery plus 12 months",
        },
        "dr": {"rpo": "0 for ledger, 5 minutes for off-chain data", "rto": "2 hours"},
        "interop": ["GS1 EPCIS 2.0", "MQTT", "EDI X12 / EDIFACT", "REST/JSON"],
    },
    368: {  # K-12 adaptive learning, $700k / 14 months, Python + React, COPPA + FERPA + GDPR
        "pattern": "microservices",
        "rationale": "Growth from 50,000 to two million students across regions, with distinct AI recommendation, assessment, gamification, collaboration and dashboard features, calls for separately scalable services. Python suits the AI services and React the web and tablet clients; regional deployments help meet GDPR for international users.",
        "advantages": [
            "Scales to two million students with peak school-hour loads",
            "AI services evolve independently",
            "Regional deployments for data residency",
        ],
        "disadvantages": [
            "Complex operations across regions",
            "Strong governance needed for children's data",
            "Higher initial cost",
        ],
        "cost": [620000.0, 15000.0],
        "resources": [
            (
                "Kubernetes clusters per region",
                {"nodes": "6 x 4 vCPU / 16 GB"},
                {"type": "cluster autoscaling", "trigger": "school-hour schedules and CPU > 60%"},
                2500.0,
            ),
            (
                "Managed PostgreSQL per region",
                {"instance": "8 vCPU / 32 GB", "replicas": "2"},
                {"type": "read replicas and partitioning"},
                1200.0,
            ),
            ("GPU nodes for model training", {"gpus": "2, on demand"}, {"type": "scheduled"}, 800.0),
        ],
        "security": [
            (
                "COPPA parental consent and children's data minimization",
                5,
                ["gdpr"],
                25,
                "personally_identifiable_information",
                TLS,
                {
                    "parent": ["give or revoke consent", "view child's progress"],
                    "teacher": ["view own students"],
                    "student": ["use learning features"],
                },
                ["Verifiable parental consent records", "Data minimization reviews"],
            ),
            (
                "FERPA and GDPR controls for education records",
                5,
                ["gdpr", "iso27001"],
                20,
                "personally_identifiable_information",
                {"at_rest": "AES-256", "in_transit": "TLS 1.3"},
                {"school_admin": ["manage school data"], "dpo": ["handle data subject requests"]},
                ["Disclosure records", "Data subject request log"],
            ),
        ],
        "database": "hybrid",
        "ml": [
            (
                "Adaptive content recommender based on learning pace",
                "weekly",
                ["assessment results", "time on task", "content metadata"],
                {"mastery_prediction_auc": 0.78},
                {"training": "GPU on demand"},
                [
                    "COPPA: no behavioural advertising",
                    "FERPA: educational use only",
                    "GDPR: explainable recommendations",
                ],
            ),
            (
                "Dynamic assessment difficulty (item response theory)",
                "monthly",
                ["item responses"],
                {"calibration_error": 0.05},
                {"training": "CPU batch"},
                ["Teachers can review and override"],
            ),
        ],
        "integrations": [
            (
                "rest",
                "OneRoster CSV/JSON",
                "nightly",
                "rosters for 200 to thousands of schools",
                {"auth": "OAuth 2.0"},
            ),
            ("rest", "LTI 1.3", "real-time", "launches from school LMSs", {"auth": "signed JWTs"}),
        ],
        "performance": [
            ("availability during school hours", 99.95, "percent", 5),
            ("p95 API latency", 300.0, "ms", 4),
            ("dashboard load time", 2.0, "seconds", 3),
        ],
        "audit": [
            1825,
            ["parental consent change", "student record access", "data export", "grade change"],
            {
                "coppa": ["verifiable parental consent"],
                "ferpa": ["record of disclosures"],
                "gdpr": ["article 30 records", "article 8 child consent"],
            },
        ],
        "api": [
            "OAuth 2.0 / OIDC with school SSO",
            {"student": "120", "teacher": "300", "parent": "60"},
            "https://api.example-k12.com/docs",
        ],
        "fallbacks": [
            "Static lesson plans if recommendations are unavailable",
            "Offline mode on tablets with later sync",
            "Queue roster imports and retry",
        ],
        "channels": ["PagerDuty", "status page", "email to district administrators"],
        "team": 12,
        "critical": [
            "consent management",
            "adaptive recommendation service",
            "assessment engine",
            "multi-region deployment",
        ],
        "risks": {
            "children's privacy breach": "minimization, encryption and strict access controls",
            "scaling to two million students": "regional sharding and load testing",
            "multi-language content quality": "native-speaker review",
        },
        "maintenance": [
            "Annual COPPA/FERPA/GDPR compliance review",
            "Translation updates",
            "Model fairness reviews each term",
        ],
        "compliance": ["COPPA", "FERPA", "GDPR"],
        "retention": {
            "student records": "per district contract, deleted within 60 days after contract end",
            "consent records": "3 years after consent ends",
            "logs": "1 year",
        },
        "dr": {
            "rpo": "15 minutes",
            "rto": "1 hour",
            "strategy": "multi-AZ per region with cross-region backups",
        },
        "interop": ["OneRoster 1.2", "LTI 1.3", "Caliper Analytics", "OpenID Connect"],
    },
    369: {  # IoT smart farming, $400k / 9 months, low-cost hardware, offline, ISO/IEC 29100
        "pattern": "event_driven",
        "rationale": "Sensors, drones and irrigation controllers in areas with limited connectivity produce intermittent event streams, so an event-driven design with edge gateways that buffer and act locally is the best fit. Events feed time-series storage, crop-yield analytics and the dashboard, while integration with government subsidy databases runs as scheduled batch jobs.",
        "advantages": [
            "Works with intermittent connectivity",
            "Local irrigation decisions at the edge",
            "Scales to 100,000 farms by adding gateways and partitions",
        ],
        "disadvantages": [
            "Edge device management overhead",
            "Eventual consistency of farm data",
            "Debugging distributed events is harder",
        ],
        "cost": [360000.0, 9000.0],
        "resources": [
            (
                "Edge gateways (low-cost ARM with LoRaWAN)",
                {"buffer": "14 days local storage", "local_rules": "irrigation control offline"},
                {"type": "one gateway per farm cluster"},
                70.0,
            ),
            (
                "MQTT broker cluster",
                {"nodes": "3 x 4 vCPU / 8 GB"},
                {"type": "add nodes", "trigger": "connections > 100,000"},
                600.0,
            ),
            (
                "Time-series database",
                {"instance": "8 vCPU / 32 GB", "storage": "4 TB"},
                {"type": "sharding by region"},
                1200.0,
            ),
        ],
        "security": [
            (
                "Encrypted IoT transmissions and device identity",
                5,
                ["iso27001"],
                20,
                "confidential",
                {"transport": "MQTT over TLS / LoRaWAN AES-128", "at_rest": "AES-256"},
                {"device": ["publish telemetry"], "farmer": ["view own farm", "control irrigation"]},
                ["Device certificate log"],
            ),
            (
                "ISO/IEC 29100 privacy controls and regional data localisation",
                5,
                ["gdpr"],
                25,
                "personally_identifiable_information",
                {"storage": "in-region databases where local law requires"},
                {
                    "farmer": ["consent to data sharing"],
                    "government_partner": ["read subsidy-relevant data with consent"],
                },
                ["Consent records", "Cross-border transfer register"],
            ),
        ],
        "database": "time_series",
        "ml": [
            (
                "Crop yield prediction (gradient boosted trees)",
                "seasonal",
                ["soil moisture", "weather", "drone imagery indices", "historical yields"],
                {"mape_percent": 12.0},
                {"training": "CPU batch"},
                ["Farmer consent for data use"],
            ),
            (
                "Drone image crop stress detection (CNN)",
                "monthly",
                ["drone RGB and multispectral imagery"],
                {"f1": 0.8},
                {"training": "1 GPU on demand"},
                ["Imagery stored in-region"],
            ),
        ],
        "integrations": [
            (
                "rest",
                "JSON or CSV",
                "daily batch",
                "subsidy eligibility for up to 100,000 farms",
                {"auth": "government-issued API credentials", "transport": "TLS 1.3"},
            ),
            (
                "custom",
                "MQTT JSON",
                "every 15 minutes per sensor, buffered offline",
                "tens of millions of readings per day at full scale",
                {"auth": "device certificates"},
            ),
        ],
        "performance": [
            ("platform availability", 99.5, "percent", 5),
            ("irrigation decision latency at the edge", 5.0, "seconds", 5),
            ("dashboard load on 3G", 4.0, "seconds", 4),
        ],
        "audit": [
            1095,
            [
                "irrigation command",
                "data sharing consent change",
                "subsidy data exchange",
                "device registration",
            ],
            {
                "iso_iec_29100": ["consent and choice", "use limitation"],
                "iso27001": ["logging and monitoring"],
            },
        ],
        "api": [
            "OAuth 2.0 for apps, certificates for devices",
            {"farmer_app": "60", "government_integration": "300"},
            "https://api.example-smartfarm.com/docs",
        ],
        "fallbacks": [
            "Edge rules keep irrigation running offline",
            "SMS summaries when the app has no connection",
            "Retry subsidy submissions with a dead-letter queue",
        ],
        "channels": ["SMS in local languages", "mobile push notification", "email to field support"],
        "team": 8,
        "critical": [
            "edge gateway software",
            "offline-capable mobile app",
            "MQTT ingestion",
            "government database integration",
        ],
        "risks": {
            "low-cost device reliability": "remote health checks and spare stock",
            "connectivity gaps": "local buffering and SMS fallback",
            "regional data laws": "in-region storage and consent controls",
        },
        "maintenance": [
            "OTA firmware updates",
            "Local language content updates",
            "Seasonal model retraining",
        ],
        "compliance": ["ISO/IEC 29100", "regional data privacy and localisation laws"],
        "retention": {
            "sensor readings": "3 years, then aggregates",
            "drone imagery": "2 seasons",
            "subsidy records": "as required by the government programme",
        },
        "dr": {"rpo": "1 hour (14 days buffered at the edge)", "rto": "4 hours"},
        "interop": ["MQTT", "LoRaWAN", "ISO 11783 (ISOBUS) for farm equipment", "REST/JSON"],
    },
}


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--source", type=Path, default=None)
    args = parser.parse_args()
    records = json.loads(fetch_eval_json(args.source).read_text(encoding="utf-8"))
    oracles = json.loads(ORACLE_FILE.read_text(encoding="utf-8")) if ORACLE_FILE.exists() else {}

    def add(index: int, response: str, basis: str) -> None:
        tid = task_id_for(index)
        if tid in oracles:
            return
        oracles[tid] = {
            "response": response,
            "basis": basis,
            "checks": "code-only (deterministic, no judge)",
            "source": SOURCE,
        }

    for index, (answer, basis) in ROUTING.items():
        add(index, answer, basis)
    for index, text in HEALTH.items():
        add(
            index,
            text,
            "all four requested sections, written from this prompt's air quality, medical and activity data",
        )
    for index, record in enumerate(records):
        name = record.get("agent_name")
        if name == "PlannerAgent":
            add(index, *planner(record))
        elif name in ("Player X", "Player O"):
            add(index, *tictactoe(record))
    for index, project in ARCHITECTURE.items():
        add(
            index,
            architecture(project),
            "schema-complete architecture plan for this project's requirements, scale, budget and compliance",
        )

    ORACLE_FILE.write_text(
        json.dumps(dict(sorted(oracles.items())), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"{len(oracles)} oracle replies in {ORACLE_FILE}")


if __name__ == "__main__":
    main()
