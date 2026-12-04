"""把 TIA 数据块表转换成设备变量导入表。"""

from collections import defaultdict
import csv
from dataclasses import dataclass
from pathlib import Path
import re

from field_codes import base_code, identifier, output_names, source_for_block
from naming_rules import NamingSettings, load_settings, validate_settings
from pdf_reader import Field, read_pdf
from xlsx_writer import write_workbook


@dataclass(frozen=True)
class TypeRule:
    dotnet: str
    prefix: str
    import_length: int
    storage_bytes: int


# 导入表长度与 PLC 字节占用独立；标准 S7 STRING 还占用两个头字节。
TYPE_RULES = {
    "byte": TypeRule("System.Byte", "DBB", 1, 1),
    "lreal": TypeRule("System.Double", "DBW", 4, 8),
    "int": TypeRule("System.UInt16", "DBW", 1, 2),
    "dint": TypeRule("System.UInt32", "DBD", 2, 4),
    "string[20]": TypeRule("System.String", "DBW", 10, 22),
}

GROUP_CODES = {
    "SENT": "reachSent", "INSENT": "inSent",
    "CONTTYPE": "sendTask", "FLOW": "sendTask", "CONTNO": "sendTask",
    "PUT": "canPut", "PUTOK": "putDone", "PICK": "canPick", "PICKOK": "pickDone",
}


@dataclass(frozen=True)
class ConversionResult:
    row_count: int
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class NamedField:
    field: Field
    rule: TypeRule
    source: str
    code: str

    @property
    def tail(self) -> str:
        return "_".join(filter(None, (self.code, self.field.station)))

    @property
    def name(self) -> str:
        return f"{self.source}_{self.tail}"


def name_fields(fields: list[Field]) -> list[NamedField]:
    siblings = defaultdict(set)
    for field in fields:
        siblings[field.db, field.station].add(field.description.upper())
        if field.comment:
            siblings[field.db, field.station].add(field.comment.upper())

    named = []
    for field in fields:
        raw_type = re.sub(r"\s+", "", field.plc_type).casefold()
        rule = TYPE_RULES.get(raw_type)
        if rule is None:
            raise ValueError(f"第 {field.page} 页的“{field.description}”使用了尚未配置的类型 {field.plc_type}。")
        source = source_for_block(field.block, field.db)
        code = base_code(field.description, field.comment, siblings[field.db, field.station])
        if not code:
            raise ValueError(f"第 {field.page} 页 DB{field.db} 的字段“{field.description}”缺少可用的变量名。")
        named.append(NamedField(field, rule, source, code))
    return named


def names_for_item(item, naming, tail=None):
    field = item.field
    try:
        if tail is None:
            tail = item.tail
        return output_names(naming, db=field.db, source=item.source, tail=tail, code=item.code,
                            field=field.description, description=field.comment or field.description,
                            station=field.station)
    except ValueError as exc:
        raise ValueError(f"第 {field.page} 页 DB{field.db}「{'.'.join(field.path) or field.description}」：{exc}") from exc


def _qualified_tails(items):
    blocks = defaultdict(list)
    for item in items:
        blocks[item.field.db].append(item)
    for db, block in blocks.items():
        db_tag = f"DB{db}" if len(blocks) > 1 else ""
        scopes = defaultdict(list)
        for item in block:
            scope = ""
            if len(block) > 1:
                # Keep meaningful array/structure names, with the station appearing only at the end.
                scope = identifier("_".join(part for part in item.field.path[:-1] if part.isascii()))
                station = item.field.station
                if station and scope.casefold().endswith("_" + station.casefold()):
                    scope = scope[:-(len(station) + 1)]
                elif scope.casefold() == station.casefold():
                    scope = ""
            scopes[scope.casefold()].append((item, scope))
        for members in scopes.values():
            for ordinal, (item, scope) in enumerate(members, 1):
                locator = ""
                if len(members) > 1:
                    offset = item.field.offset
                    locator = f"BYTE{offset}" if offset is not None else f"ROW{ordinal}"
                yield item, "_".join(filter(None, (item.code, db_tag, scope, locator, item.field.station)))


def resolved_names(items, naming, *, preview=None):
    """Apply the actual DB prefixes and templates before resolving default-name collisions."""
    groups = defaultdict(list)
    names = {}
    for item in items:
        if preview is not None and item.tail.casefold() != preview.tail.casefold():
            continue
        try:
            default, name = names_for_item(item, naming)
        except ValueError:
            if preview is None or item == preview:
                raise
            continue
        names[item] = name
        groups[item.tail.casefold(), default.casefold(), name.casefold()].append(item)
    for group in groups.values():
        if len(group) > 1 and (preview is None or preview in group):
            for item, tail in _qualified_tails(group):
                if preview is None or item == preview:
                    names[item] = names_for_item(item, naming, tail)[1]
    return names


def _reference_offsets(block: list[NamedField]) -> list[int] | None:
    """只复用已核对过的整块布局，避免给新增或移动的字段套用旧地址。"""
    if block[0].field.db != 601:
        return None
    path = Path(__file__).with_name("1F_DB601.csv")
    with path.open(encoding="utf-8", newline="") as stream:
        reference = list(csv.DictReader(stream))
    if len(reference) != len(block):
        return None
    offsets = []
    for item, row in zip(block, reference):
        field, rule = item.field, item.rule
        if (item.name, field.description.upper(), rule.dotnet) != (
            row["变量名"], row["变量描述"].upper(), row["数据类型"]
        ):
            return None
        match = re.fullmatch(rf"DB{field.db}\.{rule.prefix}([0-9]+)", row["参考地址"])
        if match is None:
            return None
        offset = int(match[1])
        if any(known is not None and known != offset for known in (field.offset, field.layout_anchor)):
            return None
        offsets.append(offset)
    return offsets


def _resolve_offsets(block: list[NamedField], estimate: bool, warnings: list[str]) -> list[int]:
    db = block[0].field.db
    missing = sum(item.field.offset is None for item in block)
    if missing:
        baseline = _reference_offsets(block)
        if baseline is not None:
            warnings.append(f"DB{db} 有 {missing} 个偏移量未在 PDF 中显示。整块字段与 1F.xlsx 一致，已使用样表中的对应地址。")
            return baseline
        if not estimate:
            first = next(item.field for item in block if item.field.offset is None)
            raise ValueError(
                f"第 {first.page} 页 DB{db} 的“{first.description}”等 {missing} 个字段缺少偏移量，且没有匹配的参考地址。\n"
                "请使用带偏移量的 PDF，或勾选“按标准布局估算未知偏移量”后重新生成。"
            )
        warnings.append(
            f"DB{db} 有 {missing} 个偏移量按标准非优化布局估算。用于设备前，请在 PLC 工程中逐项核对这些地址。"
        )
    cursor = 0
    offsets = []
    previous_scope = ()
    for item in block:
        field = item.field
        offset = field.offset
        scope = field.path[:-1]
        if offset is None:
            # 标准布局在字边界开始复合类型和多字节字段，连续 Byte 紧挨存储。
            align_word = item.rule.storage_bytes > 1 or scope != previous_scope
            offset = field.layout_anchor
            if offset is None:
                offset = cursor + (cursor % 2 if align_word else 0)
        if offset < cursor:
            raise ValueError(
                f"第 {field.page} 页 DB{db} 的“{field.description}”起始偏移量 {offset} 与前一字段的存储范围重叠。"
                "请核对 PDF 中的字段顺序、类型和实际偏移量。"
            )
        offsets.append(offset)
        cursor = offset + item.rule.storage_bytes
        previous_scope = scope
    return offsets


def _make_tables(fields: list[Field], estimate: bool, naming: NamingSettings = NamingSettings()):
    blocks = defaultdict(list)
    named = name_fields(fields)
    for item in named:
        blocks[item.field.db].append(item)
    warnings = []
    addresses = {}
    for block in blocks.values():
        db = block[0].field.db
        if block[0].source == f"DB{db}" and naming.prefix_for(db) is None:
            warnings.append(f"DB{db} 未指定前缀，已使用 DB{db}_。可在“变量名规则”里填写此块的前缀。")
        for item, offset in zip(block, _resolve_offsets(block, estimate, warnings)):
            addresses[item] = f"DB{item.field.db}.{item.rule.prefix}{offset}"
        empty_members = [item.field for item in block if item.field.station.casefold() == "empty"]
        if empty_members and empty_members[0].station_note:
            warnings.append(f"DB{empty_members[0].db} 的 Empty 结构已导出 {len(empty_members)} 条变量。"
                            f"PDF 中的结构注释为“{empty_members[0].station_note}”。")

    names = resolved_names(named, naming)
    rows = []
    members = defaultdict(list)
    used_names = {}
    for index, item in enumerate(named, start=1):
        field, rule = item.field, item.rule
        label = field.comment or field.description
        location = f"第 {field.page} 页 DB{field.db}「{'.'.join(field.path) or field.description}」"
        name = names[item]
        key = name.casefold()
        if key in used_names:
            raise ValueError(f"变量名“{name}”重复，对应{used_names[key]}和{location}。"
                             "请在变量名规则中调整模板，例如加上 {站台} 或 {方向}。")
        used_names[key] = location
        trigger = any("req" in text.casefold() for text in (field.description, item.name, name, label))
        rows.append((str(index), name, rule.dotnet, addresses[item], str(rule.import_length),
                     str(trigger), f"CV01.{name}", label, ""))
        group = GROUP_CODES.get(item.code)
        group_source = item.source if item.source in ("WCS", "PLC") else naming.prefix_for(field.db)
        if group and group_source == "WCS" and field.station:
            members[f"wcs_{group}_{field.station}"].append(name)
    groups = [(name, "0", "", ",".join(names)) for name, names in members.items()]
    return rows, groups, tuple(warnings)


def convert_pdf(input_path, output_path, *, estimate_offsets: bool = False,
                naming: NamingSettings | None = None) -> ConversionResult:
    source, target = Path(input_path), Path(output_path)
    if source.suffix.casefold() != ".pdf" or not source.is_file():
        raise ValueError("请选择一个存在的 PDF 文件。")
    if target.suffix.casefold() != ".xlsx":
        raise ValueError("输出文件需要使用 .xlsx 扩展名。")
    if not target.parent.is_dir():
        raise ValueError("输出目录不存在，请重新选择保存位置。")

    if naming is None:
        naming = load_settings()
    validate_settings(naming)
    fields = read_pdf(source)
    if not fields:
        raise ValueError("没有找到设备变量。请选择带有名称、数据类型和偏移量的 TIA 数据块 PDF。")
    rows, groups, warnings = _make_tables(fields, estimate_offsets, naming)
    try:
        write_workbook(target, rows, groups)
    except PermissionError as exc:
        raise ValueError("无法保存工作簿。请关闭已打开的同名 Excel 文件，或选择可写的保存目录。") from exc
    return ConversionResult(len(rows), warnings)
