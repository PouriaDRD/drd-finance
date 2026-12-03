"""Bound untrusted spreadsheet containers before they reach a workbook parser.

This policy intentionally accepts plain, single-sheet financial workbooks only.
No extraction to disk, external resolution, formula evaluation or subprocesses.
"""

import csv
import io
import posixpath
import re
import stat
import unicodedata
import zipfile
from dataclasses import dataclass
from pathlib import PurePosixPath
from xml.etree.ElementTree import ParseError

from defusedxml import ElementTree as XML
from defusedxml.common import DefusedXmlException

MAX_BYTES = 2 * 1024 * 1024
MAX_ROWS = 1000
MAX_COLUMNS = 14
MAX_CELL = 32767
MAX_EXPANDED = 24 * 1024 * 1024
MAX_MEMBER = 12 * 1024 * 1024
MAX_MEMBERS = 100
MAX_NODES = 250000
MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
DOC_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
ALLOWED_FIXED = {
    "[Content_Types].xml",
    "_rels/.rels",
    "docProps/app.xml",
    "docProps/core.xml",
    "xl/workbook.xml",
    "xl/_rels/workbook.xml.rels",
    "xl/styles.xml",
    "xl/sharedStrings.xml",
    "xl/theme/theme1.xml",
}
ALLOWED_PATTERN = re.compile(
    r"xl/(?:worksheets/sheet[1-9][0-9]*\.xml|worksheets/_rels/sheet[1-9][0-9]*\.xml\.rels|tables/table[1-9][0-9]*\.xml)"
)
ALLOWED_REL = {
    DOC_REL + kind
    for kind in (
        "officeDocument",
        "extended-properties",
        "worksheet",
        "styles",
        "theme",
        "sharedStrings",
        "table",
    )
} | {REL_NS + "/metadata/core-properties"}
CELL_ADDRESS = re.compile(r"([A-N])([1-9][0-9]{0,3})\Z")
# Opaque formatting and metadata are allowed; executable or linked content is not.
FORBIDDEN_TAGS = {
    "f",
    "formula",
    "formula1",
    "formula2",
    "calculatedcolumnformula",
    "totalsrowformula",
    "definedname",
    "externalreference",
    "externalreferences",
    "externalbook",
    "oleobject",
    "oleobjects",
    "control",
    "controls",
    "hyperlink",
    "hyperlinks",
    "drawing",
    "legacydrawing",
    "connection",
    "querytable",
    "ddelink",
    "olelink",
    "webpublishitems",
    "extlst",
    "alternatecontent",
}


class SpreadsheetRejected(ValueError):
    """An upload does not match the restricted spreadsheet policy."""


@dataclass(frozen=True)
class Spreadsheet:
    """Bounded immutable upload; filename is never used as a filesystem path."""

    kind: str
    data: bytes


def read_upload(upload) -> Spreadsheet:
    """Enforce actual byte count, a simple filename and an allowed extension."""
    name = upload.name
    if (
        not isinstance(name, str)
        or not name
        or len(name) > 255
        or any(ord(c) < 32 for c in name)
        or any(c in name for c in "/\\:")
    ):
        raise SpreadsheetRejected("Invalid filename.")
    kind = name.rsplit(".", 1)[-1].lower()
    if "." not in name or kind not in {"csv", "xlsx"}:
        raise SpreadsheetRejected("Unsupported file format.")
    if not 0 < upload.size <= MAX_BYTES:
        raise SpreadsheetRejected("Invalid file size.")
    upload.seek(0)
    data = upload.read(MAX_BYTES + 1)
    upload.seek(0)
    if not 0 < len(data) <= MAX_BYTES or len(data) != upload.size:
        raise SpreadsheetRejected("Invalid file size.")
    if kind == "xlsx" and not data.startswith(b"PK\x03\x04"):
        raise SpreadsheetRejected("Invalid workbook signature.")
    return Spreadsheet(kind, data)


def validate_text(text: str) -> str:
    """Reject binary/control characters; allow legitimate Persian joiners and whitespace."""
    if len(text) > MAX_CELL or any(
        (unicodedata.category(c) in {"Cc", "Cs"} and c not in "\t\r\n") or c in "\ufffe\uffff"
        for c in text
    ):
        raise SpreadsheetRejected("Invalid cell text.")
    return text


def needs_escape(text: str) -> bool:
    """Detect spreadsheet operators, including leading whitespace/invisible characters."""
    if text.startswith(("'", "\t", "\r", "\n")):
        return True
    first = next((c for c in text if not c.isspace() and unicodedata.category(c) != "Cf"), "")
    return first in {"=", "+", "-", "@", "＝", "＋", "－", "＠"}


def escape_text(value: object) -> str:
    """Prefix dangerous text, never change actual numeric cells."""
    text = "" if value is None else str(value)
    validate_text(text)
    return "'" + text if needs_escape(text) else text


def unescape_text(value: object) -> str:
    """Reverse the application's explicit, reversible export escaping."""
    text = validate_text("" if value is None else str(value))
    if text.startswith("'") and needs_escape(text[1:]):
        return text[1:]
    return text


def csv_rows(data: bytes):
    """Parse strict UTF-8 CSV with bounded row count, width and cell size."""
    if not 0 < len(data) <= MAX_BYTES:
        raise SpreadsheetRejected("Invalid CSV size.")
    text = data.decode("utf-8-sig", errors="strict")
    if any(ord(c) < 32 and c not in "\t\r\n" or c in "\ufffe\uffff" for c in text):
        raise SpreadsheetRejected("Invalid CSV text.")
    for number, row in enumerate(csv.reader(io.StringIO(text, newline=""), strict=True), 1):
        if number > MAX_ROWS + 1 or len(row) > MAX_COLUMNS:
            raise SpreadsheetRejected("CSV dimensions exceed limits.")
        yield [validate_text(cell) for cell in row]


def _allowed_name(name: str) -> bool:
    return name in ALLOWED_FIXED or bool(ALLOWED_PATTERN.fullmatch(name))


def _relationship_target(name: str, target: str) -> str:
    """Resolve only internal package references, never network addresses."""
    if not target or any(c in target for c in "\\:%?#") or any(ord(c) < 32 for c in target):
        raise SpreadsheetRejected("Unsupported relationship target.")
    if target.startswith("/"):
        result = target[1:]
    else:
        base = "" if name == "_rels/.rels" else str(PurePosixPath(name).parent.parent)
        result = posixpath.normpath(posixpath.join(base, target))
    if not _allowed_name(result):
        raise SpreadsheetRejected("Unsupported relationship target.")
    return result


def _inspect_xml(name, raw, names):
    root = XML.fromstring(raw, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    if name.endswith(".rels"):
        if root.tag != f"{{{REL_NS}}}Relationships":
            raise SpreadsheetRejected("Invalid relationships.")
        ids = set()
        for item in root:
            key = item.get("Id")
            if (
                item.tag != f"{{{REL_NS}}}Relationship"
                or not key
                or key in ids
                or item.get("TargetMode", "Internal") != "Internal"
                or item.get("Type") not in ALLOWED_REL
                or _relationship_target(name, item.get("Target", "")) not in names
            ):
                raise SpreadsheetRejected("Unsupported workbook relationship.")
            ids.add(key)
    if name == "[Content_Types].xml":
        if root.tag != f"{{{CT_NS}}}Types":
            raise SpreadsheetRejected("Invalid content types.")
        declared = set()
        prefix = "application/vnd.openxmlformats-officedocument."
        allowed_types = {
            "xl/workbook.xml": prefix + "spreadsheetml.sheet.main+xml",
            "xl/styles.xml": prefix + "spreadsheetml.styles+xml",
            "xl/sharedStrings.xml": prefix + "spreadsheetml.sharedStrings+xml",
            "xl/theme/theme1.xml": prefix + "theme+xml",
            "docProps/core.xml": "application/vnd.openxmlformats-package.core-properties+xml",
            "docProps/app.xml": prefix + "extended-properties+xml",
        }
        for item in root:
            kind = item.get("ContentType", "")
            if item.tag == f"{{{CT_NS}}}Default":
                extension = item.get("Extension", "")
                key = ("default", extension)
                expected = {
                    "xml": "application/xml",
                    "rels": "application/vnd.openxmlformats-package.relationships+xml",
                }.get(extension)
            elif item.tag == f"{{{CT_NS}}}Override":
                part = item.get("PartName", "")
                if not part.startswith("/") or part[1:] not in names:
                    raise SpreadsheetRejected("Invalid declared part.")
                part = part[1:]
                key = ("override", part)
                expected = allowed_types.get(part)
                if re.fullmatch(r"xl/worksheets/sheet[1-9][0-9]*\.xml", part):
                    expected = prefix + "spreadsheetml.worksheet+xml"
                elif re.fullmatch(r"xl/tables/table[1-9][0-9]*\.xml", part):
                    expected = prefix + "spreadsheetml.table+xml"
            else:
                raise SpreadsheetRejected("Unsupported content type declaration.")
            if key in declared or expected is None or kind != expected:
                raise SpreadsheetRejected("Unsupported content type.")
            declared.add(key)
        if ("override", "xl/workbook.xml") not in declared:
            raise SpreadsheetRejected("Missing workbook declaration.")
    count = 0
    stack = [(root, 1)]
    while stack:
        item, depth = stack.pop()
        if (
            depth > 64
            or len(item.attrib) > 64
            or any(len(value) > MAX_CELL for value in item.attrib.values())
        ):
            raise SpreadsheetRejected("XML nesting or attributes exceed limits.")
        stack.extend((child, depth + 1) for child in item)
        count += 1
        if count > MAX_NODES:
            raise SpreadsheetRejected("XML complexity exceeds limits.")
        if item.tag.rsplit("}", 1)[-1].lower() in FORBIDDEN_TAGS:
            raise SpreadsheetRejected("Active workbook content is not supported.")
        if item.text:
            validate_text(item.text)
        if item.tag == f"{{{MAIN_NS}}}row":
            if (
                not re.fullmatch(r"[1-9][0-9]{0,3}", item.get("r", ""))
                or int(item.get("r")) > MAX_ROWS + 1
            ):
                raise SpreadsheetRejected("Worksheet row exceeds limits.")
        if item.tag == f"{{{MAIN_NS}}}c":
            match = CELL_ADDRESS.fullmatch(item.get("r", ""))
            if (
                not match
                or int(match[2]) > MAX_ROWS + 1
                or item.get("t", "n") not in {"n", "s", "inlineStr", "str", "b", "d"}
            ):
                raise SpreadsheetRejected("Unsupported worksheet cell.")
    if name == "xl/workbook.xml":
        sheets = root.findall(f"{{{MAIN_NS}}}sheets/{{{MAIN_NS}}}sheet")
        if len(sheets) != 1 or sheets[0].get("state", "visible") != "visible":
            raise SpreadsheetRejected("Exactly one visible sheet is required.")
    if name.startswith("xl/worksheets/sheet"):
        if root.tag != f"{{{MAIN_NS}}}worksheet":
            raise SpreadsheetRejected("Invalid worksheet.")
        # Do not trust dimension metadata; enforce real row/cell addresses and uniqueness.
        previous = 0
        for row in root.findall(f"{{{MAIN_NS}}}sheetData/{{{MAIN_NS}}}row"):
            index = int(row.get("r"))
            cells = set()
            if index <= previous:
                raise SpreadsheetRejected("Invalid worksheet row order.")
            previous = index
            for cell in row.findall(f"{{{MAIN_NS}}}c"):
                match = CELL_ADDRESS.fullmatch(cell.get("r", ""))
                if not match or int(match[2]) != index or match[1] in cells:
                    raise SpreadsheetRejected("Invalid worksheet cell order.")
                cells.add(match[1])
    return count


def validate_xlsx(data: bytes) -> None:
    """Inspect every member and all XML, with no extraction or external access."""
    if not 0 < len(data) <= MAX_BYTES or not data.startswith(b"PK\x03\x04"):
        raise SpreadsheetRejected("Invalid workbook size or signature.")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            names = {item.filename for item in entries}
            if (
                len(entries) > MAX_MEMBERS
                or len(names) != len(entries)
                or sum(i.file_size for i in entries) > MAX_EXPANDED
            ):
                raise SpreadsheetRejected("Workbook archive exceeds limits.")
            if (
                not {
                    "[Content_Types].xml",
                    "_rels/.rels",
                    "xl/workbook.xml",
                    "xl/_rels/workbook.xml.rels",
                }
                <= names
                or sum(bool(re.fullmatch(r"xl/worksheets/sheet[1-9][0-9]*\.xml", n)) for n in names)
                != 1
            ):
                raise SpreadsheetRejected("Unsupported workbook layout.")
            total_nodes = 0
            for item in entries:
                mode = item.external_attr >> 16
                if (
                    not _allowed_name(item.filename)
                    or item.is_dir()
                    or stat.S_ISLNK(mode)
                    or item.flag_bits & 1
                    or item.compress_type not in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}
                    or item.file_size > MAX_MEMBER
                ):
                    raise SpreadsheetRejected("Unsupported workbook member.")
                with archive.open(item) as stream:
                    raw = stream.read(MAX_MEMBER + 1)
                if len(raw) != item.file_size or len(raw) > MAX_MEMBER:
                    raise SpreadsheetRejected("Invalid expanded workbook size.")
                total_nodes += _inspect_xml(item.filename, raw, names)
                if total_nodes > MAX_NODES:
                    raise SpreadsheetRejected("Workbook complexity exceeds limits.")
    except (
        zipfile.BadZipFile,
        ParseError,
        DefusedXmlException,
        RuntimeError,
        OSError,
        UnicodeError,
        KeyError,
    ) as exc:
        raise SpreadsheetRejected("Invalid workbook structure.") from exc
