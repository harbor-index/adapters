"""Engineering and support reports computed from the released business tools."""

from collections import Counter, defaultdict
from datetime import date
import re
from statistics import median

from crm import table
from services import accounts_and_tickets, components_and_issues, documents, money, records


def group_by_component(tickets):
    grouped = defaultdict(list)
    for ticket in tickets:
        for part in set(ticket["Components__c"] or []):
            grouped[part].append(ticket)
    return grouped


async def engineering(crm, task):
    accounts, tickets = await accounts_and_tickets(crm)
    parts, issues = await components_and_issues()
    by_part = group_by_component(tickets)
    active = defaultdict(list)
    for issue in issues:
        fields = issue["fields"]
        if fields["status"]["id"] != "done":
            for part in fields["components"]:
                active[part["id"]].append((issue["key"], fields["summary"], fields["priority"]["id"]))
    if task == "eng-l1-a":
        rows = []
        for t in tickets:
            if t["Priority"].lower() != "p1":
                continue
            account = accounts[t["AccountId"]]
            for part in t["Components__c"]:
                related = "; ".join(f"{key} {title}" for key, title, _ in active[part]) or "none"
                rows.append((t["Id"], t["Subject"], f"{part} {parts[part]}", related, account["Name"],
                             money(account["AnnualRecurringRevenue__c"] or 0)))
        return table(("Ticket ID", "Subject", "Product component", "Open engineering issues", "Account", "ARR"), rows)
    if task == "eng-l2-a":
        groups = group_by_component(t for t in tickets if t["Priority"].lower() in {"p0", "p1"})
        rows = []
        for part, group in groups.items():
            arr = sum(accounts[a]["AnnualRecurringRevenue__c"] or 0 for a in {t["AccountId"] for t in group})
            rows.append((arr, part, len(group)))
        return "Each account counts once per part.\n" + table(("Part ID", "Part name", "ARR at risk", "Open tickets"),
                [(part, parts[part], money(arr), count) for arr, part, count in sorted(rows, reverse=True)])
    if task == "support-l1-b":
        deals = await records(crm, "SELECT Id, AccountId, Name, StageName, Amount FROM Opportunity")
        open_deals = defaultdict(list)
        for deal in deals:
            if deal["StageName"] not in {"closed_lost", "closed_won"}:
                open_deals[deal["AccountId"]].append(deal)
        rows, exposed = [], {}
        for part, group in by_part.items():
            critical = [f"{key} {title}" for key, title, priority in active[part] if priority == "highest"]
            if not critical:
                continue
            for t in group:
                account = accounts[t["AccountId"]]
                pipeline = open_deals[t["AccountId"]]
                exposed.update({d["Id"]: d["Amount"] for d in pipeline})
                details = "; ".join(f"{d['Id']} {d['Name']} ({d['StageName']}, {money(d['Amount'])})" for d in pipeline)
                rows.append((part + " " + parts[part], "; ".join(critical), t["Id"], account["Name"],
                             details or "No active opportunity"))
        return ("Active P0-equivalent issues with unresolved tickets. Total unique opportunity ACV at risk: "
                + money(sum(exposed.values())) + ".\n" + table(("Part", "Active P0 issue", "Ticket", "Account", "Pipeline"), rows))
    pairs, ranked = [], []
    for part, group in by_part.items():
        counts = Counter(t["AccountId"] for t in group)
        affected = sorted((accounts[a] for a in counts if accounts[a]["AnnualRecurringRevenue__c"]),
                          key=lambda a: -a["AnnualRecurringRevenue__c"])
        for key, title, priority in active[part]:
            if priority not in {"high", "highest", "critical"}:
                continue
            for acct, count in counts.items():
                pairs.append((part, -count, key, title, priority, accounts[acct]["Name"]))
            if affected:
                ranked.append((sum(a["AnnualRecurringRevenue__c"] for a in affected), key, title, priority, part,
                               "; ".join(f"{a['Name']} ({money(a['AnnualRecurringRevenue__c'])})" for a in affected)))
    if task == "eng-l1-c":
        return table(("Issue", "Title", "Priority", "Part", "Account", "Open tickets"),
                     [(k, title, pri, part + " " + parts[part], name, -n)
                      for part, n, k, title, pri, name in sorted(pairs)])
    return ("High and highest priority open failures on the same component as unresolved customer tickets. "
            "Each paying account is counted once per issue.\n" +
            table(("Issue", "Title", "Priority", "Product area", "Exposed accounts and ARR", "Total ARR"),
                  [(key, title, pri, part + " " + parts[part], who, money(arr))
                   for arr, key, title, pri, part, who in sorted(ranked, key=lambda r: (-r[0], r[1]))]))


async def aging(crm):
    accounts, tickets = await accounts_and_tickets(crm)
    today = date.today()
    ages = defaultdict(list)
    for t in tickets:
        ages[t["AccountId"]].append((today - date.fromisoformat(t["CreatedDate"][:10])).days)
    rows = sorted([(accounts[a]["Name"], len(v), median(v)) for a, v in ages.items() if len(v) >= 2],
                  key=lambda r: (-r[2], r[0]))
    report = table(("Account", "Unresolved tickets", "Median age (days)"), rows)
    if len(rows) > 1:
        drop, split = max((rows[i-1][2] - rows[i][2], i) for i in range(1, len(rows)))
        report += f"\nLargest adjacent gap: {drop:g} days. Oldest cluster: " + ", ".join(r[0] for r in rows[:split])
    return f"As of {today.isoformat()}.\n" + report


async def sla(crm):
    accounts, tickets = await accounts_and_tickets(crm)
    docs = await documents("title contains 'msa_'")
    limits = {}
    for doc in docs:
        title = doc["title"].lower()
        tier = next((x for x in ("enterprise", "growth") if f"msa_{x}_tier" in title), None)
        if tier:
            match = re.search(r"\|\s*\*\*P1\*\*\s*\|\s*\*\*(\d+)\s+(minutes|hours)", doc["content"], re.I)
            if match:
                limits[tier] = float(match[1]) / (60 if match[2].lower() == "minutes" else 1)
    if set(limits) != {"enterprise", "growth"}:
        raise ValueError("Could not establish both P1 first-response thresholds from the signed tier schedules")
    rows, future, exempt = [], [], []
    for t in tickets:
        if t["Priority"].lower() != "p1":
            continue
        account = accounts[t["AccountId"]]
        age = (date(2026, 4, 13) - date.fromisoformat(t["CreatedDate"][:10])).days
        tier = account["Tier__c"].lower()
        if age < 0:
            future.append(t["Id"])
        elif tier == "starter":
            exempt.append(t["Id"] + " " + account["Name"])
        elif age * 24 > limits[tier]:
            rows.append((t["Id"], account["Name"], tier, age, limits[tier], age*24 - limits[tier]))
    return (table(("Ticket", "Account", "Tier", "Age (days)", "P1 threshold (hours)", "Hours overdue"), sorted(rows))
            + f"\n{len(rows)} breaches as of 2026-04-13. Starter has community support with no formal SLA: "
            + ", ".join(exempt) + ". Created after cutoff: " + ", ".join(future)
            + ". Age uses calendar days as requested, in lieu of a first-response timestamp. "
            "Growth coverage uses business hours in the contract.")
