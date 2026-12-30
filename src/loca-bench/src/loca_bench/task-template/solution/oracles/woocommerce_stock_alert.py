"""Oracle: list products below their safety threshold and alert the manager."""

import asyncio
import re
from pathlib import Path

from apps import App

TITLE = "WooCommerce Stock Alert"


async def low_stock_products() -> list[dict]:
    low, page = [], 1
    async with App("woocommerce") as shop:
        while batch := await shop.json("woo_products_list", perPage=100, page=page):
            for product in batch:
                meta = {m["key"]: m["value"] for m in product["meta_data"]}
                if product["stock_quantity"] < int(meta["stock_threshold"]):
                    low.append(product | {"meta": meta})
            page += 1
    return low


async def record(low: list[dict]) -> str:
    async with App("google_sheet") as sheets:
        books = {b["title"]: b["id"] for b in await sheets.json("list_spreadsheets")}
        book = books[TITLE]
        [tab] = await sheets.json("list_sheets", spreadsheet_id=book)
        data = await sheets.json("get_sheet_data", spreadsheet_id=book, sheet=tab)
        existing = data["valueRanges"][0]["values"]
        header = existing[0]
        rows = []
        for product in low:
            values = {
                "Product ID": product["id"],
                "Product Name": product["name"],
                "SKU": product["sku"],
                "Current Stock": product["stock_quantity"],
                "Safety Threshold": product["meta"]["stock_threshold"],
                "Supplier Name": product["meta"].get("supplier", ""),
            }
            rows.append([values.get(column, "") for column in header])
        first = len(existing) + 1
        await sheets.text(
            "update_cells",
            spreadsheet_id=book,
            sheet=tab,
            range=f"A{first}:{chr(64 + len(header))}{first + len(rows) - 1}",
            data=rows,
        )
    return f"https://docs.google.com/spreadsheets/d/{book}"


async def main() -> None:
    low = await low_stock_products()
    link = await record(low)

    template = Path("stock_alert_email_template.md").read_text(encoding="utf-8")
    subject = re.search(r"## Email Subject\n(.+)", template)[1]
    body = template.split("## Email Body")[1].strip()
    manager = Path("purchasing_manager_email.txt").read_text().strip()
    credentials = Path("admin_credentials.txt").read_text()
    login = dict(re.findall(r"^(Email|Password): (\S+)$", credentials, re.MULTILINE))
    async with App("email") as mail:
        await mail.text("login", email=login["Email"], password=login["Password"])
        for product in low:
            fields = {
                "product_name": product["name"],
                "sku": product["sku"],
                "current_stock": product["stock_quantity"],
                "threshold": product["meta"]["stock_threshold"],
                "supplier_name": product["meta"].get("supplier", "N/A"),
                "supplier_contact": product["meta"].get("supplier_contact", "N/A"),
                "google_sheets_link": link,
            }
            await mail.text(
                "send_email",
                to=manager,
                subject=subject.format(**fields),
                body=body.format(**fields),
            )
    print(f"Alerted on {len(low)} products")


asyncio.run(main())
