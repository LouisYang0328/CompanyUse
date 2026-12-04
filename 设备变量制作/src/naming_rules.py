"""设备变量的命名规则与本地配置。"""

from dataclasses import dataclass
from functools import cached_property
import json
import os
from pathlib import Path
import re
import sys
import tempfile


_CASES = ("original", "upper", "lower")
_PLACEHOLDERS = ("站台", "字段", "方向", "默认名", "点位后缀")
_BRACES = re.compile(r"\{([^{}]*)\}|[{}]")
_SEPARATORS = re.compile(r"[,\r\n]")
_ABBREVIATION = r"[A-Za-z0-9]+(?:_[A-Za-z0-9]+)*"
_CODE_TEMPLATE = re.compile(r"(\{方向\}_|(?:WCS|PLC)_)(" + _ABBREVIATION + r")(\{点位后缀\}|_\{站台\}|)", re.I)


def template_code(template: str) -> str | None:
    match = _CODE_TEMPLATE.fullmatch(template)
    return match[2] if match else None


def with_abbreviation(template: str, code: str) -> str:
    if not re.fullmatch(_ABBREVIATION, code):
        raise ValueError("缩写请填写英文字母或数字，多个词可用下划线分隔，例如 PALLET_NO。")
    match = _CODE_TEMPLATE.fullmatch(template)
    if match:
        return match[1] + code + match[3]
    return "{方向}_" + code + "{点位后缀}"


@dataclass(frozen=True)
class NameRule:
    match: str
    template: str
    enabled: bool = True


@dataclass(frozen=True)
class BlockPrefix:
    db: int
    prefix: str

    def __post_init__(self):
        if type(self.db) is not int or not 1 <= self.db <= 65535:
            raise ValueError("DB 块号须为 1 到 65535 之间的整数。")
        prefix = self.prefix.strip().rstrip("_") if isinstance(self.prefix, str) else ""
        if not prefix.isidentifier():
            raise ValueError(f"DB{self.db} 的前缀请使用英文字母、数字和下划线，例如 PLC_STATUS。"
                             "首字符不能为数字。")
        if prefix.upper() in ("PLC", "WCS"):
            prefix = prefix.upper()
        object.__setattr__(self, "prefix", prefix)


@dataclass(frozen=True)
class NamingSettings:
    case: str = "original"
    rules: tuple[NameRule, ...] = ()
    block_prefixes: tuple[BlockPrefix, ...] = ()
    removed_fields: frozenset[str] = frozenset()

    def __post_init__(self):
        if not isinstance(self.removed_fields, (list, tuple, set, frozenset)) or not all(
                isinstance(value, str) and value.strip() for value in self.removed_fields):
            raise ValueError("已删除字段应为字段名列表。")
        object.__setattr__(self, "removed_fields", frozenset(v.strip().casefold() for v in self.removed_fields))
        if not isinstance(self.rules, (list, tuple)):
            raise ValueError("命名规则列表格式有误。")
        object.__setattr__(self, "rules", tuple(self.rules))
        if not isinstance(self.block_prefixes, (list, tuple)):
            raise ValueError("DB 前缀配置应为列表。")
        object.__setattr__(self, "block_prefixes", tuple(self.block_prefixes))

    @cached_property
    def _prefix_index(self):
        prefixes = {}
        for number, item in enumerate(self.block_prefixes, 1):
            if not isinstance(item, BlockPrefix):
                raise ValueError(f"第 {number} 条 DB 前缀配置格式有误。")
            if item.db in prefixes:
                raise ValueError(f"第 {number} 条 DB 前缀配置重复使用块号 DB{item.db}。每个块号只能设置一次。")
            prefixes[item.db] = item.prefix
        return prefixes

    def prefix_for(self, db: int) -> str | None:
        prefix = self._prefix_index.get(db)
        if prefix and not prefix.isascii():
            raise ValueError(f"请在“DB 块前缀”中将 DB{db} 的“{prefix}”改为英文前缀，例如 PLC_STATUS。")
        return prefix

    @cached_property
    def _index(self):
        if self.case not in _CASES:
            raise ValueError("大小写设置须为 original（保留）、upper（大写）或 lower（小写）。")
        index = {}
        for number, rule in enumerate(self.rules, 1):
            if not isinstance(rule, NameRule):
                raise ValueError(f"第 {number} 条命名规则格式有误。")
            if not isinstance(rule.enabled, bool):
                raise ValueError(f"第 {number} 条规则的 enabled（启用状态）须为 true 或 false。")
            if not isinstance(rule.match, str) or not rule.match.strip():
                raise ValueError(f"第 {number} 条命名规则的匹配文字不能为空。")
            if not isinstance(rule.template, str) or not rule.template.strip():
                raise ValueError(f"第 {number} 条命名规则的名称模板不能为空。")
            if _SEPARATORS.search(rule.template):
                raise ValueError(f"第 {number} 条名称模板含有英文逗号或换行，会影响变量组的导入。")
            for token in _BRACES.finditer(rule.template):
                if token[1] is None:
                    raise ValueError(f"第 {number} 条名称模板的大括号不成对。")
                if token[1] not in _PLACEHOLDERS:
                    raise ValueError(f"第 {number} 条模板有未知占位符 {token[0]}。"
                                     "可使用 {站台}、{字段}、{方向}、{默认名} 或 {点位后缀}。")
            if rule.enabled:
                index.setdefault(rule.match.strip().casefold(), number)
        return index


def validate_settings(settings: NamingSettings) -> None:
    """检查规则，可在保存或导出前调用。"""
    if not isinstance(settings, NamingSettings):
        raise ValueError("命名配置格式有误。")
    _ = settings._index
    _ = settings._prefix_index


def _check_template_text(template: str, number: int) -> None:
    if not _BRACES.sub("", template).isascii():
        raise ValueError(f"第 {number} 条规则的变量名模板含非英文字符。请使用英文缩写，保留需要的占位符。")


def apply_name(settings: NamingSettings, *, field: str, description: str, station: str,
               direction: str, default_name: str, field_value: str | None = None,
               suffix: str = "", base_alias: str = "") -> str:
    """按顺序取首条已启用的匹配规则，先展开模板，再转换大小写。"""
    validate_settings(settings)
    index = settings._index
    positions = [index.get(field.strip().casefold()), index.get(description.strip().casefold())]
    alias_rule = index.get(base_alias.casefold())
    if alias_rule is not None and "{点位后缀}" in settings.rules[alias_rule - 1].template:
        positions.append(alias_rule)
    first = min((number for number in positions if number is not None), default=None)
    name = default_name
    if first is not None:
        template = settings.rules[first - 1].template
        _check_template_text(template, first)
        if "{站台}" in template and not (station or "").strip():
            raise ValueError(f"字段“{field}”匹配第 {first} 条规则，但该字段没有站台值，"
                             "无法替换 {站台}。请调整该规则。")
        name = template.format_map({"站台": station, "字段": field if field_value is None else field_value,
                                    "方向": direction, "默认名": default_name, "点位后缀": suffix})
        if _SEPARATORS.search(name):
            raise ValueError(f"字段“{field}”按第 {first} 条规则生成的变量名含有英文逗号或换行，"
                             "请调整该规则。")
        name = name.strip()
    if not name or not name.strip():
        raise ValueError(f"字段“{field}”生成的变量名为空，请检查名称模板。")
    if not name.isascii():
        raise ValueError(f"字段“{field}”生成的变量名“{name}”含非英文字符。请在变量名规则中填写英文缩写。")
    if settings.case == "upper":
        return name.upper()
    if settings.case == "lower":
        return name.lower()
    return name


def settings_path() -> Path:
    folder = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[1]
    return folder / "命名规则.json"


def _from_json(data) -> NamingSettings:
    if not isinstance(data, dict) or not data or not data.keys() <= {"case", "rules", "block_prefixes", "removed_fields"}:
        raise ValueError("配置应是含 case（大小写）、rules（命名规则）或 block_prefixes（DB 前缀）的 JSON 对象。")
    rules = data.get("rules", [])
    if not isinstance(rules, list):
        raise ValueError("rules 应为命名规则列表。")
    parsed = []
    for number, rule in enumerate(rules, 1):
        if not isinstance(rule, dict) or rule.keys() not in ({"match", "template"}, {"match", "template", "enabled"}):
            raise ValueError(f"第 {number} 条规则须包含 match（匹配文字）和 template（名称模板），"
                             "可附加 enabled（启用状态）。")
        template = rule["template"]
        if rule["match"] == "任务号" and template in ("WCS_TASKNO_{站台}", "PLC_TASKNO_{站台}"):
            template = "{方向}_TASKNO_{站台}"
        parsed.append(NameRule(rule["match"], template, rule.get("enabled", True)))
    blocks = data.get("block_prefixes", [])
    if not isinstance(blocks, list):
        raise ValueError("block_prefixes 应为 DB 前缀列表。")
    prefixes = []
    for number, block in enumerate(blocks, 1):
        if not isinstance(block, dict) or block.keys() != {"db", "prefix"}:
            raise ValueError(f"第 {number} 条 DB 前缀须包含 db（块号）和 prefix（前缀）。")
        try:
            prefixes.append(BlockPrefix(block["db"], block["prefix"]))
        except ValueError as exc:
            raise ValueError(f"第 {number} 条 DB 前缀配置有误：{exc}") from exc
    settings = NamingSettings(data.get("case", "original"), tuple(parsed), tuple(prefixes), data.get("removed_fields", ()))
    validate_settings(settings)
    return settings


def load_settings(path=None) -> NamingSettings:
    target = settings_path() if path is None else Path(path)
    try:
        with target.open(encoding="utf-8-sig") as stream:
            return _from_json(json.load(stream))
    except FileNotFoundError:
        return NamingSettings(rules=(NameRule("任务号", "{方向}_TASKNO_{站台}"),))
    except json.JSONDecodeError as exc:
        raise ValueError(f"命名配置 {target} 的 JSON 格式有误（第 {exc.lineno} 行，第 {exc.colno} 列）。"
                         "请在命名设置中重新编辑并保存。") from exc
    except UnicodeDecodeError as exc:
        raise ValueError(f"命名配置 {target} 应使用 UTF-8 编码。请在命名设置中重新编辑并保存。") from exc
    except ValueError as exc:
        raise ValueError(f"命名配置 {target} 有误：{exc} 请在命名设置中重新编辑并保存。") from exc
    except OSError as exc:
        raise ValueError(f"无法读取命名配置 {target}，请检查文件及读取权限。") from exc


def save_settings(settings: NamingSettings, path=None) -> None:
    validate_settings(settings)
    # 旧文件中的中文模板和前缀仍可打开修改，保存时检验将启用的设置。
    for number, rule in enumerate(settings.rules, 1):
        if rule.enabled:
            _check_template_text(rule.template, number)
    for block in settings.block_prefixes:
        settings.prefix_for(block.db)
    target = settings_path() if path is None else Path(path)
    contents = {
        "case": settings.case,
        "rules": [{"match": rule.match, "template": rule.template, "enabled": rule.enabled}
                  for rule in settings.rules],
        "block_prefixes": [{"db": item.db, "prefix": item.prefix} for item in settings.block_prefixes],
    }
    if settings.removed_fields:
        contents["removed_fields"] = sorted(settings.removed_fields)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=target.parent,
                                         prefix=".naming-", suffix=".tmp", delete=False) as stream:
            temp_path = Path(stream.name)
            json.dump(contents, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_path, target)
    except OSError as exc:
        raise ValueError(f"无法保存命名配置 {target}，请检查目录和文件的写入权限。") from exc
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
