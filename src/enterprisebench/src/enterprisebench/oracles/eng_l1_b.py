"""Rank every account by the number of unresolved tickets."""

from crm import query, run, table, ticket_counts


async def build_answer(session):
    accounts = await query(session, "SELECT Id, Name FROM Account")
    rows = []
    for account in accounts:
        total, active = await ticket_counts(session, account["Id"])
        rows.append((account["Name"], total, active))
    rows.sort(key=lambda row: (-row[2], row[0]))
    return table(["Account", "Total tickets", "Open or in progress"], rows)


if __name__ == "__main__":
    run(build_answer)
