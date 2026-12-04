"""Write the WCS device import format using the Python standard library."""

import os
import re
import tempfile
from itertools import chain
from pathlib import Path
from string import ascii_uppercase
from unicodedata import east_asian_width
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile


VARIABLE_HEADERS = ("序号", "变量名", "数据类型", "地址", "长度", "是否触发", "Redis变量名", "变量描述", "数据")
GROUP_HEADERS = ("组名", "周期", "描述", "查看")
VARIABLE_WIDTHS = (6.64, 26.57, 17.19, 16.02, 6.64, 11.33, 32.42, 19.53, 6.64)
GROUP_WIDTHS = (25.39, 6.64, 6.64, 64.06)
TYPE_NAMES = ("Boolean", "SByte", "Byte", "Int16", "UInt16", "Int32", "UInt32", "Char", "String", "Single", "Double")
HIDDEN_SHEET = "HIDDEN_DROPDOWN_OPTIONS"

MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE_NS = "http://schemas.openxmlformats.org/package/2006"
MIME_PREFIX = "application/vnd.openxmlformats-officedocument.spreadsheetml."
INVALID_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
EXCEL_ESCAPE = re.compile(r"_(?=x[0-9a-fA-F]{4}_)")


def _xml(root):
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _relationships(entries):
    root = ET.Element("Relationships", xmlns=f"{PACKAGE_NS}/relationships")
    for number, (kind, target) in enumerate(entries, start=1):
        ET.SubElement(root, "Relationship", Id=f"rId{number}", Type=f"{REL_NS}/{kind}", Target=target)
    return _xml(root)


def _write_structure(archive):
    names = (HIDDEN_SHEET, "设备变量", "设备变量组")
    relationships = [("worksheet", f"worksheets/sheet{i}.xml") for i in range(1, len(names) + 1)]
    relationships.extend([("styles", "styles.xml"), ("sharedStrings", "sharedStrings.xml")])
    archive.writestr("_rels/.rels", _relationships([("officeDocument", "xl/workbook.xml")]))
    archive.writestr("xl/_rels/workbook.xml.rels", _relationships(relationships))

    types = ET.Element("Types", xmlns=f"{PACKAGE_NS}/content-types")
    ET.SubElement(types, "Default", Extension="rels", ContentType="application/vnd.openxmlformats-package.relationships+xml")
    ET.SubElement(types, "Default", Extension="xml", ContentType="application/xml")
    for kind, target in [("sheet.main", "workbook.xml"), *relationships]:
        ET.SubElement(types, "Override", PartName=f"/xl/{target}", ContentType=f"{MIME_PREFIX}{kind}+xml")
    archive.writestr("[Content_Types].xml", _xml(types))

    book = ET.Element("workbook", {"xmlns": MAIN_NS, "xmlns:r": REL_NS})
    views = ET.SubElement(book, "bookViews")
    ET.SubElement(views, "workbookView", firstSheet="1", activeTab="1")
    sheets = ET.SubElement(book, "sheets")
    for index, name in enumerate(names, start=1):
        sheet = ET.SubElement(sheets, "sheet", {"name": name, "sheetId": str(index), "r:id": f"rId{index}"})
        if name == HIDDEN_SHEET:
            sheet.set("state", "hidden")
    archive.writestr("xl/workbook.xml", _xml(book))

    styles = f'''<styleSheet xmlns="{MAIN_NS}">
      <fonts count="2">
        <font><sz val="11"/><name val="宋体"/><charset val="134"/></font>
        <font><sz val="12"/><name val="宋体"/><charset val="134"/></font>
      </fonts>
      <fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>
      <borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>
      <cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
      <cellXfs count="2">
        <xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"><alignment vertical="center"/></xf>
        <xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1" applyAlignment="1">
          <alignment horizontal="center" vertical="center"/>
        </xf>
      </cellXfs>
      <cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
    </styleSheet>'''
    archive.writestr("xl/styles.xml", styles.encode("utf-8"))


def _write_sheet(archive, index, rows, column_widths, string_ids):
    root = ET.Element("worksheet", xmlns=MAIN_NS)
    dimension = ET.SubElement(root, "dimension")
    views = ET.SubElement(root, "sheetViews")
    view = ET.SubElement(views, "sheetView", workbookViewId="0")
    if index == 2:
        view.set("tabSelected", "1")
    ET.SubElement(view, "selection", activeCell="A1", sqref="A1")
    ET.SubElement(root, "sheetFormatPr", defaultColWidth="9", defaultRowHeight="13.5")
    fit_columns = {}
    if column_widths:
        cols = ET.SubElement(root, "cols")
        for number, width in enumerate(column_widths, start=1):
            col = ET.SubElement(cols, "col", min=str(number), max=str(number), width=str(width), customWidth="1")
            if index == 2 and number in (2, 7, 8):
                fit_columns[ascii_uppercase[number - 1]] = col

    data = ET.SubElement(root, "sheetData")
    column_count = len(column_widths) or 1
    count = 0
    row_number = 0
    for row_number, values in enumerate(rows, start=1):
        if row_number > 1048576:
            raise ValueError("记录数超过 Excel 工作表的最大行数。")
        if len(values) != column_count:
            raise ValueError(f"第 {row_number} 行应有 {column_count} 列，实际为 {len(values)} 列。")
        row = ET.SubElement(data, "row", r=str(row_number), spans=f"1:{column_count}")
        if column_widths:
            row.set("ht", "15.75")
            row.set("customHeight", "1")
        for letter, value in zip(ascii_uppercase, values):
            address = f"{letter}{row_number}"
            cell = ET.SubElement(row, "c", r=address)
            if column_widths:
                cell.set("s", "1")
            if value is None or value == "":
                continue
            value = str(value)
            if INVALID_XML.search(value) or len(value.encode("utf-16-le")) // 2 > 32767:
                raise ValueError(f"单元格 {address} 的文字过长或含有无效字符。")
            if letter in fit_columns:
                col = fit_columns[letter]
                width = min(100, 2 + sum(2 if east_asian_width(ch) in ("W", "F") else 1 for ch in value))
                if width > float(col.get("width")):
                    col.set("width", str(width))
            cell.set("t", "s")
            ET.SubElement(cell, "v").text = str(string_ids.setdefault(value, len(string_ids)))
            count += 1

    dimension.set("ref", f"A1:{ascii_uppercase[column_count - 1]}{row_number}")
    if index == 2:
        validations = ET.SubElement(root, "dataValidations", count="2")
        last_row = max(65536, row_number)
        for col, formula in [("C", f'INDIRECT("{HIDDEN_SHEET}!A$1:A$22")'), ("F", '"True,False"')]:
            rule = ET.SubElement(validations, "dataValidation", type="list", allowBlank="1",
                                 showInputMessage="1", showErrorMessage="1", sqref=f"{col}2:{col}{last_row}")
            ET.SubElement(rule, "formula1").text = formula
    ET.SubElement(root, "pageMargins", left="0.7", right="0.7", top="0.75", bottom="0.75", header="0.3", footer="0.3")
    archive.writestr(f"xl/worksheets/sheet{index}.xml", _xml(root))
    return count


def write_workbook(path, variables, groups):
    """Write the two tables without input headers. Replace the output only after successful export."""
    target = Path(path)
    options = ((f"System.{name}{suffix}",) for suffix in ("", "[]") for name in TYPE_NAMES)
    tables = (
        (options, ()),
        (chain((VARIABLE_HEADERS,), variables), VARIABLE_WIDTHS),
        (chain((GROUP_HEADERS,), groups), GROUP_WIDTHS),
    )
    string_ids = {}
    with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".wcs-", suffix=".tmp", delete=False) as handle:
        temp_path = Path(handle.name)
    try:
        with ZipFile(temp_path, "w", compression=ZIP_DEFLATED) as archive:
            _write_structure(archive)
            count = 0
            for index, (rows, widths) in enumerate(tables, start=1):
                count += _write_sheet(archive, index, rows, widths, string_ids)
            strings = ET.Element("sst", xmlns=MAIN_NS, count=str(count), uniqueCount=str(len(string_ids)))
            for value in string_ids:
                item = ET.SubElement(strings, "si")
                text = ET.SubElement(item, "t")
                if value.strip() != value:
                    text.set("xml:space", "preserve")
                text.text = EXCEL_ESCAPE.sub("_x005F_", value)
            archive.writestr("xl/sharedStrings.xml", _xml(strings))
        os.replace(temp_path, target)
    finally:
        temp_path.unlink(missing_ok=True)
