"""Rank customers with open or in-progress tickets whose subjects mention refunds."""

from collections import defaultdict

from crm import query, run, table


async def build_answer(session):
    accounts = await query(session, "SELECT Id, Name FROM Account")
    names = {a["Id"]: a["Name"] for a in accounts}
    tickets = await query(session, "SELECT Id, AccountId, Subject FROM Case "
                                   "WHERE Status IN ('open', 'in_progress')")
    matches = defaultdict(list)
    for ticket in tickets:
        if "refund" in ticket["Subject"].casefold():
            matches[names[ticket["AccountId"]]].append((ticket["Id"], ticket["Subject"]))
    rows = [(name, len(tickets), "; ".join(f"{number} ({subject})" for number, subject in sorted(tickets)))
            for name, tickets in matches.items()]
    rows.sort(key=lambda row: (-row[1], row[0]))
    return ("Matched 'refund' in the subject of open or in-progress tickets.\n\n"
            + table(["Account", "Matching tickets", "Ticket IDs and subjects"], rows))


if __name__ == "__main__":
    run(build_answer)
