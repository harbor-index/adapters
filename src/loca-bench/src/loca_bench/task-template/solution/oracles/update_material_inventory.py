"""Oracle: deduct ordered materials and sync the producible quantities."""

import asyncio
from collections import Counter, defaultdict
from decimal import Decimal

from apps import App


async def ordered_quantities(shop: App) -> Counter:
    ordered, page = Counter(), 1
    # Paid orders are the ones waiting to be processed.
    while batch := await shop.json(
        "woo_orders_list", status=["processing"], perPage=100, page=page
    ):
        for order in batch:
            for item in order["line_items"]:
                ordered[item["product_id"]["sku"]] += item["quantity"]
        page += 1
    return ordered


async def table(sheets: App, book: str, sheet: str) -> list[list]:
    data = await sheets.json("get_sheet_data", spreadsheet_id=book, sheet=sheet)
    return data["valueRanges"][0]["values"]


async def main() -> None:
    async with App("woocommerce") as shop, App("google_sheet") as sheets:
        ordered = await ordered_quantities(shop)
        [book] = await sheets.json("list_spreadsheets")
        book = book["id"]

        needs = defaultdict(dict)
        for sku, _, material, _, quantity, *_ in (await table(sheets, book, "BOM"))[1:]:
            needs[sku][material] = Decimal(str(quantity))

        rows = (await table(sheets, book, "Material_Inventory"))[1:]
        stock = {row[0]: Decimal(str(row[2])) for row in rows}
        for sku, count in ordered.items():
            for material, quantity in needs[sku].items():
                stock[material] -= quantity * count
        await sheets.text(
            "update_cells",
            spreadsheet_id=book,
            sheet="Material_Inventory",
            range=f"C2:C{len(rows) + 1}",
            data=[[float(stock[row[0]])] for row in rows],
        )

        for product in await shop.json("woo_products_list", perPage=100):
            producible = min(
                int(stock[material] // quantity)
                for material, quantity in needs[product["sku"]].items()
            )
            await shop.text(
                "woo_products_update",
                productId=product["id"],
                productData={"stock_quantity": max(producible, 0)},
            )
    print(f"Updated {len(rows)} materials")


asyncio.run(main())
