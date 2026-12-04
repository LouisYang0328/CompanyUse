"""Read expanded variable declarations from a TIA Portal data-block PDF."""

from dataclasses import dataclass, field as dataclass_field
import re
import unicodedata

from pypdf import PdfReader
from field_codes import identifier


@dataclass(frozen=True)
class Field:
    db: int
    block: str
    station: str
    station_note: str
    description: str
    plc_type: str
    offset: int | None
    page: int
    layout_anchor: int | None = None
    comment: str = ""
    path: tuple[str, ...] = ()


_BLOCK = re.compile(r"^(.+?)\s*\[\s*DB\s*(\d+)\s*\]$", re.I)
_SCALAR = r"(?:Int|DInt|LReal|Byte|String\s*\[\s*20\s*\])"
_UDT = r'"[^"]+"'
_ARRAY_TYPE = rf"Array\s*\[\s*(-?\d+)\s*\.\.\s*(-?\d+)\s*\]\s*of\s*({_UDT}|Struct|{_SCALAR})"
_ARRAY = re.compile(_ARRAY_TYPE, re.I)
_ROW = re.compile(rf"^(.+?)\s+({_SCALAR}|Struct|{_UDT})\s+(\S+)(.*)$", re.I)
# TIA can print an array declaration on several lines of the type column.
_ARRAY_START = re.compile(
    r"^(?P<indent>\s*)(?P<name>\S.*?)\s+"
    r"(?P<declaration>Array(?:\s*\[.*?)?|A(?:r(?:r(?:a)?)?)?[-‐‑\u00ad])\s+"
    r"(?P<address>-?\d+(?:\.\d+)?|\.\.\.|…)(?P<tail>(?:\s+.*)?)$", re.I
)
_FLAGS = re.compile(r"(?<!\S)(?:True|False)(?:\s+(?:True|False))*(?!\S)", re.I)
_CJK_EDGE = re.compile(r"(?<=[\u3400-\u9fff])\s+|\s+(?=[\u3400-\u9fff])")
_HEADER_CONTINUATIONS = {"HMI/OPC", "UA/Web", "API可访问", "Web", "API", "可写"}


def _compact(value):
    return "".join(value.split())


def _name(value):
    # Preserve spaces between English words. TIA's layout inserts arbitrary
    # gaps next to Chinese characters in names such as 到位上报REQ.
    return " ".join(_CJK_EDGE.sub("", value).split())


def _comment(tail):
    flags = _FLAGS.search(tail)
    if not flags:
        return ""
    tail = tail[flags.end():]
    # Wide layout padding breaks CJK words, while single spaces inside e.g.
    # “(0-未到货 1-到货)” belong to the actual comment.
    return re.sub(r"(?<=[\u3400-\u9fff]) {2,}| {2,}(?=[\u3400-\u9fff])", "", tail.strip())


def _offset(token, location):
    if token in {"...", "…"}:
        return None
    if re.fullmatch(r"[0-9]+(?:\.0+)?", token):
        return int(token.split(".")[0])
    raise ValueError(f"{location}：偏移量「{token}」不是整字节地址或省略号。")


def _read_array(lines, index, match, location):
    declaration = match["declaration"]
    while not _ARRAY.fullmatch(declaration):
        index += 1
        if index == len(lines):
            raise ValueError(f"{location}：数组声明不完整或元素类型不受支持。")
        continuation = lines[index]
        indent = len(continuation) - len(continuation.lstrip())
        if abs(indent - match.start("declaration")) > 1 or _FLAGS.search(continuation):
            raise ValueError(f"{location}：无法识别数组维度或元素类型「{declaration}」。")
        # Remove only the hyphenation marker from the end of the physical line.
        declaration = declaration.rstrip("-‐‑\u00ad") + continuation.strip()
    return declaration, index


@dataclass
class _Container:
    name: str
    kind: str
    indent: int
    path: tuple[str, ...]
    station: str
    note: str
    anchor: int | None
    location: str
    array: re.Match | None
    children: list = dataclass_field(default_factory=list)

    def add_child(self, name, kind, location):
        path = (*self.path, name)
        station = self.station
        if self.array:
            low, high, element = self.array.groups()
            index = int(low) + len(self.children)
            index_name = f"[{index}]"
            expected = self.name + index_name
            if index > int(high) or name.casefold() not in {index_name, expected.casefold()}:
                raise ValueError(f"{location}：数组未按声明展开，预期元素「{expected}」。")
            expected_kind = element if element.startswith('"') else _compact(element)
            if kind.casefold() != expected_kind.casefold():
                raise ValueError(f"{location}：数组声明的元素类型为 {element}，实际为 {kind}。")
            path = (*self.path[:-1], expected)
            station = str(index)
        self.children.append((name, kind.casefold()))
        return path, station

    def finish(self, schemas):
        if not self.children:
            raise ValueError(f"{self.location}：容器没有展开成员。请在 TIA 中展开后重新导出 PDF。")
        if self.array:
            low, high, _ = self.array.groups()
            if len(self.children) != int(high) - int(low) + 1:
                raise ValueError(f"{self.location}：数组元素不完整，应包含索引 {low} 至 {high}。")
        if self.kind.startswith('"'):
            schema = tuple(self.children)
            previous = schemas.setdefault(self.kind.casefold(), schema)
            if schema != previous:
                raise ValueError(f"{self.location}：同一 UDT {self.kind} 的展开成员数量、名称或类型不一致。")


def _default_station(name):
    name = unicodedata.normalize("NFKC", name)
    numbers = re.findall(r"[0-9]+", name)
    if len(numbers) == 1:
        return numbers[0]
    if name.isascii():
        return name
    marked = re.findall(r"([0-9]+)\s*号?(?:站台|交互点|站点)", name)
    return marked[0] if len(marked) == 1 else identifier(name)


def read_pdf(path) -> list[Field]:
    fields = []
    db = None
    block = ""
    stack = []
    schemas = {}

    with open(path, "rb") as stream:
        reader = PdfReader(stream)
        if reader.is_encrypted and not reader.decrypt(""):
            raise ValueError("PDF 受密码保护。请先导出可以直接打开的 PDF。")

        for page_number, pdf_page in enumerate(reader.pages, 1):
            try:
                text = pdf_page.extract_text(
                    extraction_mode="layout", layout_mode_space_vertically=False
                )
            except Exception as exc:
                raise ValueError(f"第 {page_number} 页无法提取文字：{exc}") from exc
            if not text or not text.strip():
                raise ValueError(f"第 {page_number} 页没有可读取的文字。请使用含文字的 TIA Portal 导出 PDF。")

            in_table = in_header = has_rows = expects_flags = False
            lines = text.splitlines()
            index = 0
            while index < len(lines):
                raw_line = lines[index]
                index += 1
                line = raw_line.strip()
                if not line:
                    continue
                title = _BLOCK.fullmatch(line)
                if title:
                    new_block = " ".join(title[1].split())
                    new_db = int(title[2])
                    if (new_db, new_block) != (db, block):
                        while stack:
                            stack.pop().finish(schemas)
                        schemas = {}
                    db, block = new_db, new_block
                    in_table = in_header = False
                    continue

                compact = _compact(line)
                if compact.startswith("名称数据类型偏移量"):
                    if db is None:
                        raise ValueError(f"第 {page_number} 页变量表缺少 [DB编号] 标题。")
                    in_table = in_header = True
                    expects_flags = "保持" in compact or "设定值" in compact
                    continue
                if not in_table:
                    if _ROW.match(line) or _FLAGS.search(line):
                        raise ValueError(f"第 {page_number} 页在表头之前出现变量行：{line[:70]}")
                    continue
                if in_header and not _ROW.match(line) and not _FLAGS.search(line) and (
                    compact in _HEADER_CONTINUATIONS
                    or compact.startswith(("HMI/OPC", "UA/Web", "API可访问"))
                ):
                    continue
                in_header = False
                if line.casefold() == "static":
                    continue

                location = f"第 {page_number} 页 DB{db}"
                array_start = _ARRAY_START.fullmatch(raw_line)
                array = None
                if array_start:
                    name = _name(array_start["name"])
                    kind, last = _read_array(lines, index - 1, array_start, f"{location}「{name}」")
                    index = last + 1
                    array = _ARRAY.fullmatch(kind)
                    addr, tail = array_start["address"], array_start["tail"]
                else:
                    row = _ROW.fullmatch(line)
                    if not row:
                        excerpt = " ".join(line.split())[:100]
                        raise ValueError(f"{location}：不支持的数据类型或无法识别的变量行「{excerpt}」。")
                    name = _name(row[1])
                    kind = row[2] if row[2].startswith('"') else _compact(row[2])
                    addr, tail = row[3], row[4]
                location += f"「{name}」"
                if "\ufffd" in line or "\x00" in line:
                    raise ValueError(f"{location}：PDF 文字含有无法解码的字符。")
                offset = _offset(addr, location)
                if expects_flags and not _FLAGS.search(tail):
                    raise ValueError(f"{location}：变量行不完整，缺少属性列。")
                # Without the TIA flags a trailing value is the default value.
                comment = _comment(tail)
                has_rows = True
                indent = len(raw_line) - len(raw_line.lstrip())
                while stack and indent <= stack[-1].indent:
                    stack.pop().finish(schemas)
                if stack:
                    parent = stack[-1]
                    path_parts, station = parent.add_child(name, kind, location)
                    station_note, anchor = parent.note, parent.anchor
                    parent.anchor = None
                else:
                    path_parts, station, station_note, anchor = (name,), "", "", None

                if array or kind.startswith('"') or kind.casefold() == "struct":
                    if array and int(array[2]) < int(array[1]):
                        raise ValueError(f"{location}：数组下标上限小于下限。")
                    stack.append(_Container(
                        name, kind, indent, path_parts, station or _default_station(name),
                        comment or station_note, offset if offset is not None else anchor,
                        location, array
                    ))
                else:
                    fields.append(Field(db, block, station, station_note, name, kind,
                                        offset, page_number, anchor, comment, path_parts))

            if not has_rows:
                raise ValueError(f"第 {page_number} 页没有识别到变量表数据。请核对该页是否为文字版数据块表格。")
    while stack:
        stack.pop().finish(schemas)
    if not fields:
        raise ValueError("PDF 中没有可导出的变量。")
    return fields
