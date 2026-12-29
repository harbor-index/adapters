"""Exercise the guest report code without a running LibreOffice instance."""

import runpy
import sys
import unittest
from unittest.mock import Mock, patch

from os_omni.adapter import ORACLES, TEMPLATE


class OfficeReportTests(unittest.TestCase):
    def test_calc_result_is_copied_before_closing_the_workbook(self):
        for case in ("budget-report", "expense"):
            with self.subTest(case=case):
                self.check_report(case)

    def check_report(self, case):
        book, writer, total = Mock(), Mock(), Mock()
        sheet = book.Sheets.getByIndex.return_value
        sheet.getCellRangeByName.return_value = total
        total.Value = 1234.0
        saved = []

        def save(doc, name):
            saved.append((doc, name))
            if doc is book:
                total.Value = None  # UNO cell is invalid after close.

        def run(script):
            exec(  # noqa: S102 - run only the bundled Oracle with a fake UNO session
                script,
                {
                    "new_doc": {"scalc": book, "swriter": writer}.__getitem__,
                    "save": save,
                },
            )

        with patch.dict(sys.modules, {"native_office": Mock(run_office=run)}):
            helper = runpy.run_path(str(TEMPLATE / "solution/office_report.py"))
        with patch.dict(
            sys.modules,
            {"office_report": Mock(write_report=helper["write_report"])},
        ):
            runpy.run_path(str(ORACLES / f"linux-cross-app-calc-writer-{case}-hard.py"))

        self.assertEqual(total.Formula, "=SUM(B2:B6)")
        book.calculateAll.assert_called_once()
        self.assertEqual([doc for doc, _ in saved], [book, writer])
        self.assertEqual([name[-4:] for _, name in saved], [".ods", ".odt"])
        self.assertTrue(
            any(
                c.args[1].endswith(": 1234")
                for c in writer.Text.insertString.call_args_list
            )
        )

    def test_meeting_documents_release_children_before_close(self):
        namespace = {}
        saved = []

        def save(doc, name):
            self.assertTrue(
                {"cursor", "table", "embedded", "document", "slide"}.isdisjoint(
                    namespace
                )
            )
            saved.append(name)

        def run(script):
            namespace.update(
                new_doc=lambda module: Mock(),
                save=save,
                paragraph=Mock(),
                blank_slide=lambda deck: Mock(Width=28000, Height=21000),
                textbox=Mock(),
                Point=Mock(),
                Size=Mock(),
                file_url=lambda name: name,
            )
            exec(script, namespace)  # noqa: S102 - bundled reference only

        with patch.dict(sys.modules, {"native_office": Mock(run_office=run)}):
            runpy.run_path(
                str(ORACLES / "linux-cross-app-writer-impress-meeting-notes-hard.py")
            )
        self.assertEqual(saved, ["meeting_notes.odt", "meeting_presentation.odp"])
        self.assertTrue({"writer", "deck"}.isdisjoint(namespace))
