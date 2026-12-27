"""Build the Calc workbook and derive the Writer report using LibreOffice."""

import json
import shlex

from common import controller

SCRIPT = """
import json
import sys
import time
from pathlib import Path

import uno

data = json.loads(sys.argv[1])
local = uno.getComponentContext()
resolver = local.ServiceManager.createInstanceWithContext(
    "com.sun.star.bridge.UnoUrlResolver", local
)
for attempt in range(45):
    try:
        ctx = resolver.resolve("uno:socket,host=localhost,port=2002;urp;StarOffice.ComponentContext")
        break
    except Exception:
        if attempt == 44:
            raise
        time.sleep(1)
desktop = ctx.ServiceManager.createInstanceWithContext("com.sun.star.frame.Desktop", ctx)
root = Path.home() / "Documents"

def save(doc, name):
    doc.storeAsURL(uno.systemPathToFileUrl(str(root / name)), ())

book = desktop.loadComponentFromURL("private:factory/scalc", "_blank", 0, ())
sheet = book.Sheets.getByIndex(0)
for col, label in enumerate(data["columns"]):
    sheet.getCellByPosition(col, 0).String = label
for row, (label, amount) in enumerate(data["rows"], start=1):
    sheet.getCellByPosition(0, row).String = label
    sheet.getCellByPosition(1, row).Value = amount
sheet.getCellRangeByName("A8").String = "Total"
total = sheet.getCellRangeByName("B8")
total.Formula = "=SUM(B2:B6)"
book.calculateAll()
save(book, data["workbook"])

doc = desktop.loadComponentFromURL("private:factory/swriter", "_blank", 0, ())
highest = max(data["rows"], key=lambda row: row[1])[0]
lowest = min(data["rows"], key=lambda row: row[1])[0]
text = doc.Text
cursor = text.createTextCursor()
cursor.ParaStyleName = "Heading 1"
text.insertString(cursor, data["heading"], False)
cursor.gotoEnd(False)
text.insertControlCharacter(cursor, 0, False)
cursor.gotoEnd(False)
cursor.ParaStyleName = "Text Body"
lines = [
    f'{data["labels"][0]}: {total.Value:g}',
    f'{data["labels"][1]}: {highest}',
    f'{data["labels"][2]}: {lowest}',
]
for index, line in enumerate(lines):
    if index:
        text.insertControlCharacter(cursor, 0, False)
        cursor.gotoEnd(False)
    text.insertString(cursor, line, False)
    cursor.gotoEnd(False)
save(doc, data["document"])
"""


def write_report(report):
    command = shlex.join(["/usr/bin/python3", "-c", SCRIPT, json.dumps(report)])
    launcher = """set -e
profile=$(mktemp -d)
soffice "-env:UserInstallation=file://$profile" --norestore --nologo --nodefault \\
    '--accept=socket,host=localhost,port=2002;urp;' >/tmp/os-omni-office-reference.log 2>&1 &
"""
    result = controller().run_bash_script(launcher + command, timeout=110)
    if result["returncode"] != 0:
        raise RuntimeError(f"Office reference failed: {result}")
