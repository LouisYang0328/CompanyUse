"""设备变量的基础缩写、数据块方向与命名预览。"""

import re
import unicodedata

from naming_rules import NamingSettings, apply_name


# 保留样表里的业务缩写。按完整字段名或注释匹配，不把“重量报警”等字段当作重量。
BASE_CODES = {
    "心跳": "HEART",
    "托盘号": "CONTNO", "托盘条码": "CONTNO", "扫码结果": "CONTNO",
    "托盘类型": "CONTTYPE",
    "重量": "WEIGHT", "托盘重量": "WEIGHT", "称重结果": "WEIGHT",
    "高度": "HEIGHT", "托盘高度": "HEIGHT",
    "载货": "LOAD", "载货状态": "LOAD", "有无货状态": "LOAD", "有无货": "LOAD",
    "设备状态": "STATE",
    "目的地": "FLOW", "目标地址": "FLOW", "目标机台号": "FLOW",
    "到位上报": "REQ", "到位上报REQ": "REQ",
    "出库申请REQ": "OUTREQ", "入库申请REQ": "INREQ",
    "回库申请REQ": "REQ",
    "到位上报SENT": "SENT", "出库申请SENT": "SENT", "入库申请SENT": "SENT", "回库申请SENT": "INSENT",
    "外检结果": "SHAPE", "拆盘机状态": "CPJSTATE", "在线离线": "ONLINE",
    "AGV卸货申请SENT": "CANPUT", "AGV卸货完成SENT": "PUTFINISH",
    "AGV取货申请SENT": "CANPICK", "AGV取货完成SENT": "PICKFINISH",
    "AGV卸货申请REQ": "PUT", "AGV卸货完成REQ": "PUTOK",
    "AGV取货申请REQ": "PICK", "AGV取货完成REQ": "PICKOK",
}


def identifier(text: str) -> str:
    """未收录的文字用码位区分，避免去掉汉字后两个不同字段变成同一个名称。"""
    normalized = unicodedata.normalize("NFKC", text)
    word = re.sub(r"[^\w]+", "_", normalized).strip("_")
    return re.sub(r"[^\x00-\x7F]", lambda match: f"U{ord(match[0]):04X}", word)


def source_for_block(block: str, db: int) -> str:
    """识别带空格、下划线、工程路径前缀或用途说明的数据块标题。"""
    words = re.findall(r"[A-Z0-9]+", block.upper())
    compact = "".join(words)
    # Some TIA titles include the block number before the direction, or Chinese
    # comments directly after it. Match whole tokens to exclude e.g. TOWCSBACKUP.
    directions = {"PLCTOWCS": "PLC", "TOWCS": "PLC", "FROMPLC": "PLC",
                  "WCSTOPLC": "WCS", "FROMWCS": "WCS", "TOPLC": "WCS"}
    for start in range(len(words)):
        for end in range(min(start + 3, len(words)), start, -1):
            direction = directions.get("".join(words[start:end]))
            if direction:
                return direction
    if compact in ("PLC", "WCS"):
        return compact
    return f"DB{db}"


def _key(text: str) -> str:
    return re.sub(r"\s+", "", text).upper()


def base_alias(field: str, description: str, removed=()) -> str:
    # TIA 注释有时在字段名称后附带括号说明或状态值列表。
    note = re.split(r"[（(:：]", description, maxsplit=1)[0]
    for value in (field, note):
        key = _key(value)
        if key in BASE_CODES and key.casefold() not in removed:
            return key
    return ""


def base_code(field: str, description: str, siblings=()) -> str:
    key = base_alias(field, description)
    if key == "入库申请SENT" and "到位上报SENT" in siblings:
        return "INSENT"
    if key == "回库申请REQ" and "到位上报REQ" in siblings:
        return "INREQ"
    return BASE_CODES[key] if key else identifier(field)


def output_names(settings: NamingSettings, *, db: int, source: str, tail: str, field: str,
                 description: str, station: str, code: str | None = None) -> tuple[str, str]:
    prefix = settings.prefix_for(db)
    direction = prefix or source
    code = code or base_code(field, description)
    alias = base_alias(field, description)
    suffix = tail.removeprefix(code)
    if alias.casefold() in settings.removed_fields:
        alias = base_alias(field, description, settings.removed_fields)
        code = BASE_CODES[alias] if alias else identifier(field)
        tail = code + suffix
    default_name = f"{direction}_{tail}"
    field_value = field if field.isascii() else code
    name = apply_name(settings, field=field, field_value=field_value, description=description, station=station,
                      direction=direction, default_name=default_name, suffix=suffix, base_alias=alias)
    if prefix:
        # A block rule applies to the whole block, including older saved templates
        # with a literal "WCS_" or "PLC_". Keep the identifier portion of the template.
        prefix = {"upper": str.upper, "lower": str.lower, "original": str}.get(settings.case, str)(prefix)
        if name.casefold().startswith(prefix.casefold() + "_"):
            name = prefix + name[len(prefix):]
        else:
            name = prefix + "_" + re.sub(r"^(?:PLC|WCS)_", "", name, count=1, flags=re.I)
    return default_name, name


def preview_name(settings: NamingSettings, *, db: int, field: str, description: str,
                 station: str, block: str) -> tuple[str, str]:
    code = base_code(field, description)
    tail = f"{code}_{station}" if station else code
    return output_names(settings, db=db, source=source_for_block(block, db), tail=tail,
                        field=field, description=description, station=station)
