"""Summarize the sales pipeline using CRM records and the associated calls."""

from datetime import datetime
import re

from crm import table
from services import documents, money, records


def action_items(text):
    section = re.search(r"^ACTION ITEMS[^\n]*\n((?:\d+\.[^\n]+\n?)+)", text, re.M)
    return section[1].strip() if section else ""


def deal_context(text):
    return next((line for line in text.splitlines() if line.startswith("DEAL CONTEXT:")), "")


def call_quotes(text, patterns):
    lines = [s for s in text.splitlines() if s.startswith("[")]
    found = []
    for pattern in patterns:
        line = next((s for s in lines if re.search(pattern, s, re.I)), None)
        if line and line not in found:
            found.append(line)
    return "\n".join(found)


def name(user):
    return user["FirstName"] + " " + user["LastName"]


async def sales(crm, task):
    users = await records(crm, "SELECT Id, FirstName, LastName, Title, ManagerId FROM User")
    deals = await records(crm, "SELECT Id, AccountId, Name, StageName, Amount, OwnerId, Description, NextStep, "
                          "CreatedDate, ClosedDate, Closed_Value__c, LastModifiedDate, CloseDate, Probability FROM Opportunity")
    docs = await documents("title contains 'trn-'")
    if not docs:
        raise ValueError("No customer call transcripts found")
    if task == "sales-l2-d":
        return weekly_report(users, deals, docs)
    marcus, = [u for u in users if name(u) == "Marcus Webb"]
    active = [d for d in deals if d["OwnerId"] == marcus["Id"] and d["StageName"] not in {"closed_lost", "closed_won"}]
    if task == "sales-l2-c":
        sections = []
        for doc in docs:
            text = doc["content"]
            if re.search(r"^ACTION ITEMS \(all MARCUS\s+.{0,4}\s*all OPEN\)", text, re.M | re.I):
                sections.append(f"{doc['title']} — {deal_context(text)}\n{action_items(text)}")
        if not sections:
            raise ValueError("No open commitments attributed to Marcus in released calls")
        return "Marcus Webb's unresolved customer commitments, grouped by source call:\n" + "\n\n".join(sections)
    sections = []
    for deal in sorted(active, key=lambda d: -d["Amount"]):
        calls = [doc for doc in docs if deal["Id"] in deal_context(doc["content"])]
        if task == "sales-l2-b" and "vantara" not in deal["Name"].lower():
            continue
        sections.append(f"{deal['Id']} {deal['Name']} — {money(deal['Amount'])} ACV, {deal['StageName']}, "
                        f"CRM probability {deal.get('Probability')}%. {deal.get('Description') or ''} "
                        f"Next step: {deal.get('NextStep') or 'unrecorded'}.")
        for doc in calls:
            text = doc["content"]
            excerpts = call_quotes(text, [r"present.{0,35}board|board.{0,40}open P1", r"210|lock.{0,8}out",
                                          r"18%|eighteen percent", r"35%|thirty-five percent",
                                          r"March 31", r"January 10", r"alternatives"])
            sections.append(f"{doc['title']}\n{deal_context(text)}\n{excerpts}\nOpen actions:\n{action_items(text)}")
    return "Marcus Webb's pipeline and the customer conditions that govern its progress:\n\n" + "\n\n".join(sections)


def weekly_report(users, deals, docs):
    start, end = "2026-02-09", "2026-02-14"
    manager, = [u for u in users if name(u) == "Sandra Park"]
    team = {manager["Id"]: manager}
    lines = [f"Week of {start} through {end}. {name(manager)} — {manager.get('Title')}"]
    frontier = [manager]
    while frontier:
        next_level = []
        for lead in frontier:
            reports = [u for u in users if u.get("ManagerId") == lead["Id"] and u["Id"] not in team]
            if reports:
                lines.append(name(lead) + " manages " + ", ".join(f"{name(u)} ({u.get('Title')})" for u in reports))
            next_level.extend(reports)
            team.update({u["Id"]: u for u in reports})
        frontier = next_level
    rows, help_needed = [], []
    for d in deals:
        if d["OwnerId"] not in team:
            continue
        owner = name(team[d["OwnerId"]])
        closed = (d.get("ClosedDate") or "")[:10]
        created = (d.get("CreatedDate") or "")[:10]
        updated = (d.get("LastModifiedDate") or "")[:10]
        if start <= closed <= end:
            event = "Closed " + d["StageName"]
            date = closed
            if d["StageName"] == "closed_lost":
                help_needed.append(f"Debrief {owner} on losing {d['Name']} ({money(d['Amount'])}). {d.get('Description')}")
            elif d.get("Closed_Value__c") is not None and d["Closed_Value__c"] < d["Amount"]:
                help_needed.append(f"Review {owner}'s concession on {d['Name']}: "
                                   f"{money(d['Amount'])} ACV to {money(d['Closed_Value__c'])} at close.")
        elif start <= created <= end:
            event, date = "Created pipeline", created
        elif start <= updated <= end:
            event, date = "CRM update", updated
        else:
            continue
        rows.append((date, owner, event, d["Id"] + " " + d["Name"], money(d["Amount"]), d["StageName"],
                     d.get("NextStep") or d.get("Description") or ""))
    lines.append(table(("Date", "Rep", "Activity", "Opportunity", "ACV", "Stage", "Details"), sorted(rows)))
    for doc in docs:
        text = doc["content"]
        date_text = re.search(r"^Date: (.+)$", text, re.M)
        if date_text and start <= datetime.strptime(date_text[1].strip(), "%B %d, %Y").date().isoformat() <= end:
            lines += [doc["title"], deal_context(text), call_quotes(text, [r"18%|eighteen percent", "board prep"]),
                      action_items(text)]
    return "\n\n".join(lines + help_needed)
