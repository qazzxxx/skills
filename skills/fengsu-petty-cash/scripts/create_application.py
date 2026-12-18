#!/usr/bin/env python3
"""Create a Fengsu petty-cash workbook from the embedded bank-payment template."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import zipfile
from decimal import Decimal, InvalidOperation
from pathlib import Path
from xml.etree import ElementTree as ET


NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
SHEET = "xl/worksheets/sheet1.xml"
SHARED = "xl/sharedStrings.xml"
FIRST_DATA_ROW = 7


class RequestError(Exception):
    pass


def q(name: str) -> str:
    return f"{{{NS}}}{name}"


def clean_name(value: str) -> str:
    return " ".join(value.replace("\u3000", " ").split())


def parse_request(message: str) -> list[tuple[str, Decimal]]:
    entries: list[tuple[str, Decimal]] = []
    seen: set[str] = set()
    for raw in message.splitlines():
        line = clean_name(raw)
        line = re.sub(r"^(?:申请备用金|备用金申请)\s*[:：]?\s*", "", line)
        if not line or line in {"申请备用金", "备用金申请"}:
            continue
        match = re.fullmatch(
            r"(.+?)\s*[:：,，]?\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)\s*(?:元|人民币)?", line
        )
        if not match:
            raise RequestError(f"无法解析这一行，请使用“姓名 金额”：{raw.strip()}")
        name = clean_name(match.group(1))
        if name in seen:
            raise RequestError(f"名单中“{name}”出现多次。")
        try:
            amount = Decimal(match.group(2).replace(",", ""))
        except InvalidOperation as exc:
            raise RequestError(f"“{name}”的金额无效。") from exc
        if amount <= 0:
            raise RequestError(f"“{name}”的金额必须大于 0。")
        seen.add(name)
        entries.append((name, amount))
    if not entries:
        raise RequestError("没有找到任何“姓名 金额”记录。")
    return entries


def ref_parts(ref: str) -> tuple[str, int]:
    match = re.fullmatch(r"([A-Z]+)([0-9]+)", ref or "")
    if not match:
        raise RequestError(f"模板单元格地址无效：{ref}")
    return match.group(1), int(match.group(2))


def col_number(letters: str) -> int:
    result = 0
    for char in letters:
        result = result * 26 + ord(char) - 64
    return result


def col_letters(number: int) -> str:
    result = ""
    while number:
        number, remainder = divmod(number - 1, 26)
        result = chr(65 + remainder) + result
    return result


def shared_strings(data: bytes) -> list[str]:
    root = ET.fromstring(data)
    return [
        "".join(node.text or "" for node in item.findall(f".//{q('t')}"))
        for item in root.findall(q("si"))
    ]


def cell_text(cell: ET.Element, strings: list[str]) -> str:
    if cell.get("t") == "s":
        value = cell.find(q("v"))
        if value is None or value.text is None:
            return ""
        index = int(value.text)
        if index >= len(strings):
            raise RequestError("模板 sharedStrings 索引无效。")
        return strings[index]
    if cell.get("t") == "inlineStr":
        return "".join(node.text or "" for node in cell.findall(f".//{q('t')}"))
    value = cell.find(q("v"))
    return "" if value is None or value.text is None else value.text


def amount_style(root: ET.Element) -> str | None:
    for col in root.findall(f".//{q('cols')}/{q('col')}"):
        if int(col.get("min", "0")) <= 3 <= int(col.get("max", "0")):
            return col.get("s")
    return None


def fill_amount(row: ET.Element, row_number: int, amount: Decimal, style: str | None) -> None:
    cells = list(row)
    target = next((cell for cell in cells if ref_parts(cell.get("r", ""))[0] == "C"), None)
    if target is None:
        attrs = {"r": f"C{row_number}"}
        if style is not None:
            attrs["s"] = style
        target = ET.Element(q("c"), attrs)
        later = next(
            (cell for cell in cells if col_number(ref_parts(cell.get("r", ""))[0]) > 3), None
        )
        row.append(target) if later is None else row.insert(cells.index(later), target)
    else:
        target.set("r", f"C{row_number}")
        target.attrib.pop("t", None)
        for child in list(target):
            target.remove(child)
    ET.SubElement(target, q("v")).text = format(amount, "f")


def renumber(row: ET.Element, row_number: int) -> None:
    row.set("r", str(row_number))
    for cell in row.findall(q("c")):
        letters, _ = ref_parts(cell.get("r", ""))
        cell.set("r", f"{letters}{row_number}")


def parse_ranges(sqref: str) -> list[tuple[str, int, str, int]]:
    result = []
    for token in sqref.split():
        start, separator, end = token.partition(":")
        start_col, start_row = ref_parts(start)
        end_col, end_row = ref_parts(end) if separator else (start_col, start_row)
        result.append((start_col, start_row, end_col, end_row))
    return result


def remap_sqref(sqref: str, row_map: dict[int, int]) -> str:
    mapped_refs: list[str] = []
    for start_col, start_row, end_col, end_row in parse_ranges(sqref):
        for column in range(col_number(start_col), col_number(end_col) + 1):
            mapped_rows = [
                row_map[row]
                for row in range(start_row, end_row + 1)
                if row in row_map
            ]
            index = 0
            while index < len(mapped_rows):
                start = index
                while index + 1 < len(mapped_rows) and mapped_rows[index + 1] == mapped_rows[index] + 1:
                    index += 1
                letters = col_letters(column)
                left, right = mapped_rows[start], mapped_rows[index]
                mapped_refs.append(
                    f"{letters}{left}" if left == right else f"{letters}{left}:{letters}{right}"
                )
                index += 1
    return " ".join(mapped_refs)


def rewrite(template: Path, output: Path, entries: list[tuple[str, Decimal]]) -> dict[str, object]:
    with zipfile.ZipFile(template, "r") as source:
        archive_info = source.infolist()
        strings = shared_strings(source.read(SHARED))
        sheet_bytes = source.read(SHEET)

    for prefix, uri in {
        "": NS,
        "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
        "xdr": "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing",
        "x14": "http://schemas.microsoft.com/office/spreadsheetml/2009/9/main",
        "mc": "http://schemas.openxmlformats.org/markup-compatibility/2006",
        "etc": "http://www.wps.cn/officeDocument/2017/etCustomData",
    }.items():
        ET.register_namespace(prefix, uri)

    root = ET.fromstring(sheet_bytes)
    sheet_data = root.find(q("sheetData"))
    if sheet_data is None:
        raise RequestError("模板中没有 sheetData。")

    rows_by_name: dict[str, ET.Element] = {}
    for row in sheet_data.findall(q("row")):
        if int(row.get("r", "0")) < FIRST_DATA_ROW:
            continue
        for cell in row.findall(q("c")):
            if ref_parts(cell.get("r", ""))[0] == "B":
                name = clean_name(cell_text(cell, strings))
                if name:
                    rows_by_name[name] = row
                break

    unknown = [name for name, _ in entries if name not in rows_by_name]
    if unknown:
        raise RequestError(f"模板中没有这些人：{'、'.join(unknown)}")

    kept = [rows_by_name[name] for name, _ in entries]
    row_map = {
        int(row.get("r", "0")): FIRST_DATA_ROW + index for index, row in enumerate(kept)
    }
    for row in sheet_data.findall(q("row")):
        if int(row.get("r", "0")) >= FIRST_DATA_ROW:
            sheet_data.remove(row)

    style = amount_style(root)
    result_rows = []
    for (name, amount), row in zip(entries, kept, strict=True):
        row_number = FIRST_DATA_ROW + len(result_rows)
        renumber(row, row_number)
        fill_amount(row, row_number, amount, style)
        sheet_data.append(row)
        result_rows.append({"name": name, "row": row_number, "amount": format(amount, "f")})

    dimension = root.find(q("dimension"))
    if dimension is not None:
        dimension.set("ref", f"A6:F{FIRST_DATA_ROW + len(result_rows) - 1}")

    for conditional in list(root.findall(q("conditionalFormatting"))):
        mapped = remap_sqref(conditional.get("sqref", ""), row_map)
        if mapped:
            conditional.set("sqref", mapped)
        else:
            root.remove(conditional)
    validations = root.find(q("dataValidations"))
    if validations is not None:
        for validation in list(validations.findall(q("dataValidation"))):
            mapped = remap_sqref(validation.get("sqref", ""), row_map)
            if mapped:
                validation.set("sqref", mapped)
            else:
                validations.remove(validation)
        if not validations.findall(q("dataValidation")):
            root.remove(validations)

    sheet_bytes = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    output = output.resolve()
    output.unlink(missing_ok=True)
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            prefix=f".{output.stem}.", suffix=".tmp", dir=output.parent, delete=False
        ) as handle:
            temporary = Path(handle.name)
            with zipfile.ZipFile(template, "r") as source, zipfile.ZipFile(
                handle, "w", compression=zipfile.ZIP_DEFLATED
            ) as target:
                for info in archive_info:
                    data = sheet_bytes if info.filename == SHEET else source.read(info.filename)
                    clone = zipfile.ZipInfo(info.filename, info.date_time)
                    clone.compress_type = info.compress_type
                    clone.external_attr = info.external_attr
                    clone.create_system = info.create_system
                    target.writestr(clone, data)
        with zipfile.ZipFile(temporary, "r") as check:
            if check.testzip() is not None:
                raise RequestError("生成的 Excel 压缩包校验失败。")
        os.replace(temporary, output)
        temporary = None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)

    return {
        "output": str(output),
        "template": str(template),
        "row_count": len(result_rows),
        "rows": result_rows,
    }


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--message", required=True, help="multi-line request text")
    parser.add_argument("--output", required=True, type=Path, help="output .xls path")
    parser.add_argument("--template", type=Path, default=root / "assets" / "template.xls")
    args = parser.parse_args()

    try:
        entries = parse_request(args.message)
        output = args.output.expanduser().resolve()
        output.parent.mkdir(parents=True, exist_ok=True)
        if output.suffix.lower() not in {".xls", ".xlsx"}:
            raise RequestError("输出文件必须是 .xls 或 .xlsx。")
        if output == args.template.expanduser().resolve():
            raise RequestError("输出文件不能覆盖模板。")
        result = rewrite(args.template.expanduser(), output, entries)
    except (OSError, RequestError, zipfile.BadZipFile) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
