"""Oracle: sync customers with one recent completed order and welcome them."""

import asyncio
import re
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

from apps import App

TABLE = "`woocommerce_crm.customers`"
STORE = "Our Store"


async def new_customers() -> list[dict]:
    """The order of every customer with exactly one completed in the last 7 days."""
    recent, page = defaultdict(list), 1
    # Compare dates: the oldest qualifying orders are exactly 7 days old.
    since = datetime.now().date() - timedelta(days=7)
    async with App("woocommerce") as shop:
        while batch := await shop.json("woo_orders_list", perPage=100, page=page):
            for order in batch:
                created = datetime.fromisoformat(order["date_created"]).date()
                if order["status"] == "completed" and created >= since:
                    recent[order["customer_email"]].append(order)
            page += 1
    return [orders[0] for orders in recent.values() if len(orders) == 1]


def quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


async def sync(orders: list[dict]) -> None:
    now = datetime.now().isoformat(timespec="seconds")
    async with App("google_cloud") as cloud:
        text = await cloud.text(
            "bigquery_run_query",
            query=f"SELECT MAX(id) AS id, MAX(woocommerce_id) AS wid FROM {TABLE}",
        )
        last_id = int(re.search(r'"id": (\d+)', text)[1])
        last_wid = int(re.search(r'"wid": (\d+)', text)[1])
        rows = []
        for n, order in enumerate(orders, 1):
            first, _, last = order["customer_name"].partition(" ")
            created = quote(order["date_created"])
            rows.append(
                f"({last_id + n}, {last_wid + n}, {quote(order['customer_email'])}, "
                f"{quote(first)}, {quote(last)}, {created}, {created}, "
                f"1, {quote(now)}, {quote(now)}, '{{}}')"
            )
        columns = (
            "id, woocommerce_id, email, first_name, last_name, date_created, "
            "first_order_date, welcome_email_sent, welcome_email_date, sync_date, "
            "metadata"
        )
        result = await cloud.text(
            "bigquery_run_query",
            query=f"INSERT INTO {TABLE} ({columns}) VALUES {', '.join(rows)}",
        )
        if "Error" in result:
            raise RuntimeError(result)


async def welcome(orders: list[dict]) -> None:
    template = Path("welcome_email_template.md").read_text(encoding="utf-8")
    template = template.replace("[Store Name]", STORE)
    subject = re.search(r"## Email Subject\n(.+)", template)[1]
    body = template.split("## Email Body")[1].strip()
    credentials = Path("admin_credentials.txt").read_text()
    login = dict(re.findall(r"^(Email|Password): (\S+)$", credentials, re.MULTILINE))
    async with App("email") as mail:
        await mail.text("login", email=login["Email"], password=login["Password"])
        for order in orders:
            fields = {
                "customer_name": order["customer_name"],
                "order_id": order["order_number"],
                "order_total": f"{order['product_price'] * order['quantity']:.2f}",
                "order_date": order["date_created"][:10],
            }
            text = body
            for key, value in fields.items():
                text = text.replace("{{" + key + "}}", value)
            to = order["customer_email"]
            await mail.text("send_email", to=to, subject=subject, body=text)


async def main() -> None:
    orders = await new_customers()
    await sync(orders)
    await welcome(orders)
    print(f"Welcomed {len(orders)} customers")


asyncio.run(main())
