"""Oracle: record the received invoices and chase the unpaid ones."""

import asyncio
import re
from collections import defaultdict
from pathlib import Path

from apps import App
from PyPDF2 import PdfReader

INVOICES = "PURCHASE_INVOICE.PUBLIC.INVOICES"
PAYMENTS = "PURCHASE_INVOICE.PUBLIC.INVOICE_PAYMENTS"
AMOUNT = r"\$([\d,]+\.\d\d)"
PAID = ("Payment received and confirmed", "paid in full", "completed", "settled")


def money(text: str) -> float:
    return float(text.replace(",", ""))


def paid_amount(text: str, total: float) -> float:
    """Amount already paid, from either the status line or the closing remark."""
    if partial := re.search(rf"(?:PARTIAL|Partial|in progress).*?{AMOUNT}", text):
        return money(partial[1])
    if "UNPAID" in text:
        return 0.0
    if "PAID" in text or any(phrase in text for phrase in PAID):
        return total
    return 0.0


def read_invoice(path: Path) -> dict:
    text = "\n".join(page.extract_text() for page in PdfReader(path).pages)
    total = money(re.search(rf"Total Amount: {AMOUNT}", text)[1])
    paid = paid_amount(text, total)
    supplier = r"(?:Supplier|Vendor|VENDOR INFORMATION):\s*\n\s*(.+)"
    return {
        "file": path.name,
        "id": re.search(r"(?:Invoice|Invoice ID|Document ID): (\S+)", text)[1],
        "date": re.search(r"Date: (\d{4}-\d\d-\d\d)", text)[1],
        "supplier": re.search(supplier, text)[1].strip(),
        "buyer": re.search(r"[\w.+-]+@[\w.-]+", text)[0],
        "total": total,
        "paid": paid,
        "outstanding": int(paid < total),
    }


def quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


async def main() -> None:
    invoices = [read_invoice(p) for p in sorted(Path("files").glob("*.pdf"))]
    async with App("snowflake") as warehouse:
        rows = ", ".join(
            f"({quote(i['id'])}, {quote(i['supplier'])}, {i['total']}, "
            f"{quote(i['buyer'])}, {quote(i['date'])})"
            for i in invoices
        )
        await warehouse.text(
            "write_query",
            query=(
                f"INSERT INTO {INVOICES} (INVOICE_ID, SUPPLIER_NAME, INVOICE_AMOUNT, "
                f"PURCHASER_EMAIL, INVOICE_DATE) VALUES {rows}"
            ),
        )
        rows = ", ".join(
            f"({quote(i['id'])}, {i['paid']}, {i['outstanding']})" for i in invoices
        )
        await warehouse.text(
            "write_query",
            query=(
                f"INSERT INTO {PAYMENTS} "
                f"(INVOICE_ID, PAYMENT_AMOUNT, OUTSTANDING_FLAG) VALUES {rows}"
            ),
        )
        # The simulated warehouse has no ALTER TABLE. Repeating CREATE TABLE updates the
        # column descriptions and keeps the rows.
        await warehouse.text(
            "create_table",
            query=(
                f"CREATE TABLE {PAYMENTS} (INVOICE_ID VARCHAR(100), "
                "PAYMENT_AMOUNT DECIMAL(15,2) DEFAULT 0.00, "
                "OUTSTANDING_FLAG INTEGER DEFAULT 1 COMMENT '0=Paid, 1=Outstanding')"
            ),
        )

    pending = defaultdict(list)
    for invoice in invoices:
        if invoice["outstanding"]:
            pending[invoice["buyer"]].append(invoice["file"])
    async with App("email") as mail:
        for buyer, files in pending.items():
            await mail.text(
                "send_email",
                to=buyer,
                subject="Process Outstanding Invoices",
                body="Please process these outstanding invoices:\n" + "\n".join(files),
            )
    print(f"Recorded {len(invoices)} invoices, {len(pending)} managers contacted")


asyncio.run(main())
