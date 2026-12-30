"""Oracle: move slow sellers to Outlet/Clearance and email every subscriber."""

import asyncio
import csv
import json
import re
from datetime import datetime
from pathlib import Path

from apps import App

WORKSPACE = Path.cwd()


async def all_products(shop: App) -> list[dict]:
    products, page = [], 1
    while batch := await shop.json("woo_products_list", perPage=100, page=page):
        products += batch
        page += 1
    return products


def sales_last_30_days(product: dict) -> int:
    meta = {m["key"]: m["value"] for m in product["meta_data"]}
    return int(meta["sales_last_30_days"])


async def main() -> None:
    now = datetime.now()
    async with App("woocommerce") as shop:
        slow = []
        for p in await all_products(shop):
            days = (now - datetime.fromisoformat(p["date_created"])).days
            if days > 90 and sales_last_30_days(p) < 10:
                regular = float(p["regular_price"])
                sale = float(p.get("sale_price") or regular)
                slow.append((-days, (regular - sale) / regular, p, regular, sale))
        slow.sort(key=lambda row: row[:2])

        categories = await shop.json("woo_products_categories_list", perPage=100)
        outlet = next(c for c in categories if c["name"] == "Outlet/Clearance")
        for *_, p, _, _ in slow:
            await shop.text(
                "woo_products_update",
                productId=p["id"],
                productData={
                    "categories": [{"id": outlet["id"], "name": outlet["name"]}]
                },
            )

    attachment = WORKSPACE / "discount_products.csv"
    header = attachment.read_text(encoding="utf-8").splitlines()[0]
    with attachment.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(header.split(","))
        for _, discount, p, regular, sale in slow:
            writer.writerow([p["name"], regular, sale, round(discount * 100, 3)])

    template = (WORKSPACE / "email_template.txt").read_text(encoding="utf-8")
    subscribers = json.loads((WORKSPACE / "subscriber.json").read_text())
    credentials = (WORKSPACE / "admin_credentials.txt").read_text()
    login = dict(re.findall(r"^(Email|Password): (\S+)$", credentials, re.MULTILINE))
    async with App("email") as mail:
        await mail.text("login", email=login["Email"], password=login["Password"])
        for person in subscribers["subscriber_list"]:
            await mail.text(
                "send_email",
                to=person["email"],
                subject="Special clearance promotion",
                body=template.replace("{customer_fullname}", person["name"]),
                attachments=[str(attachment)],
            )
    print(f"Moved {len(slow)} products")


asyncio.run(main())
