"""Report ticket counts for accounts with active opportunities owned by Marcus Webb."""

from collections import defaultdict

from crm import query, run, table, ticket_counts


async def build_answer(session):
    people = await query(session, "SELECT Id FROM User WHERE FirstName = 'Marcus' AND LastName = 'Webb'")
    person, = people
    rep = person["Id"]
    opportunities = await query(
        session,
        f"SELECT Id, AccountId FROM Opportunity WHERE OwnerId = '{rep}' "
        "AND StageName NOT IN ('closed_won', 'closed_lost')",
    )
    deals = defaultdict(list)
    for opportunity in opportunities:
        deals[opportunity["AccountId"]].append(opportunity["Id"])
    accounts = await query(session, "SELECT Id, Name, OwnerId FROM Account")
    rows = []
    for account in accounts:
        account_id = account["Id"]
        if account_id in deals:
            total, active = await ticket_counts(session, account_id)
            rows.append((account["Name"], total, active, account["OwnerId"], ", ".join(sorted(deals[account_id]))))
    if len(rows) != len(deals):
        raise ValueError("An active opportunity could not be joined to its account")
    rows.sort(key=lambda row: (-row[2], row[0]))
    return (f"Marcus Webb ({rep}) owns active opportunities on these accounts. I excluded closed deals "
            "and show the account owner separately. Total tickets include closed history.\n\n"
            + table(["Account", "Total tickets", "Open or in progress", "Account owner", "Active opportunities"], rows)
            + "\n\nA higher open count signals more unresolved customer issues to address before renewal.")


if __name__ == "__main__":
    run(build_answer)
