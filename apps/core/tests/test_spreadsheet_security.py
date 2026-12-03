"""Synthetic, standalone security regression fixtures; no real financial data."""

import csv
import io
import unittest
import zipfile

from openpyxl import Workbook

from apps.core.security.spreadsheet import (
    MAX_BYTES,
    MAX_ROWS,
    SpreadsheetRejected,
    csv_rows,
    escape_text,
    read_upload,
    unescape_text,
    validate_xlsx,
)


def workbook_bytes(*, formula=False, extra_sheet=False):
    """Create a minimal, legitimate financial workbook or an inert test fixture."""
    book = Workbook()
    sheet = book.active
    sheet.append(["id", "date", "persian_date", "type", "category", "amount_toman", "description"])
    sheet.append(
        [
            "example",
            "2023-03-21",
            "1402/01/01",
            "expense",
            "test",
            -100,
            "=1+1" if formula else "text",
        ]
    )
    if extra_sheet:
        book.create_sheet("extra").sheet_state = "hidden"
    out = io.BytesIO()
    book.save(out)
    book.close()
    return out.getvalue()


def rewrite(data, *, replace=None, extra=None):
    """Modify archive bytes without extracting or evaluating anything."""
    result = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(data)) as original,
        zipfile.ZipFile(result, "w", zipfile.ZIP_DEFLATED) as target,
    ):
        for entry in original.infolist():
            contents = original.read(entry)
            if replace and entry.filename == replace[0]:
                contents = replace[1](contents)
            target.writestr(entry.filename, contents)
        if extra:
            target.writestr(*extra)
    return result.getvalue()


class SpreadsheetSecurityTests(unittest.TestCase):
    def test_plain_workbook_and_csv(self):
        validate_xlsx(workbook_bytes())
        self.assertEqual(list(csv_rows("نام,مبلغ\nآزمایش,-100\n".encode()))[1], ["آزمایش", "-100"])

    def test_formula_and_hidden_sheet(self):
        for data in (workbook_bytes(formula=True), workbook_bytes(extra_sheet=True)):
            with self.subTest(), self.assertRaises(SpreadsheetRejected):
                validate_xlsx(data)

    def test_archive_parts_and_path_traversal(self):
        for name in (
            "../outside.xml",
            "xl/vbaProject.bin",
            "xl/externalLinks/externalLink1.xml",
            "xl/embeddings/object.bin",
        ):
            with self.subTest(name=name), self.assertRaises(SpreadsheetRejected):
                validate_xlsx(rewrite(workbook_bytes(), extra=(name, b"synthetic")))

    def test_external_relationship(self):
        data = rewrite(
            workbook_bytes(),
            replace=(
                "_rels/.rels",
                lambda raw: raw.replace(
                    b'Target="xl/workbook.xml"',
                    b'TargetMode="External" Target="https://example.invalid/x"',
                ),
            ),
        )
        with self.assertRaises(SpreadsheetRejected):
            validate_xlsx(data)

    def test_entity_and_dimension_spoofing(self):
        for transform in (
            lambda raw: b'<!DOCTYPE worksheet [<!ENTITY marker "synthetic">]>' + raw,
            lambda raw: raw.replace(b'r="G2"', b'r="O2"'),
            lambda raw: raw.replace(b'r="G2"', b'r="G1002"'),
        ):
            data = rewrite(workbook_bytes(), replace=("xl/worksheets/sheet1.xml", transform))
            with self.subTest(), self.assertRaises(SpreadsheetRejected):
                validate_xlsx(data)

    def test_expanded_size_limit(self):
        data = rewrite(
            workbook_bytes(), replace=("xl/styles.xml", lambda raw: b" " * (12 * 1024 * 1024 + 1))
        )
        with self.assertRaises(SpreadsheetRejected):
            validate_xlsx(data)

    def test_csv_limits_and_encoding(self):
        for data in (
            b"a,\x00b",
            b"\xff\xfe",
            b'"unterminated',
            b"a\n" * (MAX_ROWS + 2),
            b"a," * 15,
            b"a" * (MAX_BYTES + 1),
        ):
            with self.subTest(), self.assertRaises((ValueError, UnicodeError, csv.Error)):
                list(csv_rows(data))

    def test_export_text_escaping(self):
        for text in (
            "=1+1",
            " +text",
            "\ttext",
            "\u200b=1+1",
            "＝1+1",
            "'literal",
            "-description",
            "normal متن",
        ):
            self.assertEqual(unescape_text(escape_text(text)), text)
            if text != "normal متن":
                self.assertTrue(escape_text(text).startswith("'"))

    def test_actual_size_and_extension(self):
        class Upload(io.BytesIO):
            name = "test.xlsx"
            size = 10

        with self.assertRaises(SpreadsheetRejected):
            read_upload(Upload(b"not a zip!"))
        upload = Upload(b"abc")
        upload.name = "test.xlsm"
        with self.assertRaises(SpreadsheetRejected):
            read_upload(upload)
