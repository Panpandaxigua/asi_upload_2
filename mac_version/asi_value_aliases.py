# -*- coding: utf-8 -*-
"""ASI 候选值别名表。

背景：ASI 会改文案。例如产品类型 `Sports, Fitness, & Outdoors` 改名成 `Sports & Fitness`，
但 Code（`$048`）没变。客户手里的老 Excel 仍然写着旧名，直接按文本匹配就落不到页面上。

这里维护「旧文案 → 现在的文案」，供三处使用：

* `asi_bot.create_product`：文本匹配失败时用别名再试一次，最后用 Code 选中；
* `tools._eval_in_options_rule`：校验时直接提示「已改名为 X」；
* `asi_field_sync`：更新候选值后，旧值的别名仍可回落到新值。

另有一份 `REMOVED_VALUES`：被 ASI 彻底删掉、没有同一个 Code 可回落的取值。这份是硬编码的，
因为只有「页面已经不认、但老缓存里还在」的值才需要提前警告 —— 等字段更新跑过之后，
`asi_options.json` 的 `retired_options` 会把它们自动收进去，两者取并集使用。

键统一用 `_norm` 归一化后的字符串，因此逗号、`&`、大小写、多余空格都不影响命中。
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

__all__ = [
    "ALIASES",
    "ALIASES_FILE",
    "REMOVED_VALUES",
    "norm",
    "resolve",
    "hint",
    "aliases_for",
    "is_removed",
    "removed_hint",
    "runtime_aliases",
]


def norm(value: object) -> str:
    """归一化：小写、`&`→and、去掉所有非字母数字、压缩空格。"""
    text = str(value or "").strip().lower()
    if not text:
        return ""
    text = text.replace("&", " and ")
    text = re.sub(r"[^0-9a-z]+", " ", text)
    return " ".join(text.split())


# 旧文案 -> 现在接口/页面使用的文案（同一个 Code）
PRODUCT_TYPE_ALIASES = {
    "Electronics & Tech Products": "Mobile & Computer Accessories",
    "Toys, Games, & Novelties": "Toys & Games",
    "Caps & Hats": "Headwear",
    "Jewelry and Accessories": "Personal Carry & Organization",
    "Food, Beverage, & Tobacco": "Food & Beverages",
    "Sports, Fitness, & Outdoors": "Sports & Fitness",
    "Health, Beauty & Wellness": "Personal Care & Beauty",
    "School, Office, & Craft Supplies": "Office Supplies",
    "Bags & Luggage": "Bags & Totes",
    "Apparel & Outerwear": "Apparel & Performance Wear",
    "Kitchen & Dining": "Housewares",
    "Home & Garden": "Home Decor",
    "Publications": "Paper, Print, & Publications",
}

ALIASES: dict[str, dict[str, str]] = {
    "product_type": {norm(old): new for old, new in PRODUCT_TYPE_ALIASES.items()},
}

# 自动学到的别名（由 asi_field_sync.install_value_aliases 写盘）：{组: {旧名: 新名}}
ALIASES_FILE = Path(
    os.environ.get("LOCALAPPDATA") or Path.home()
) / "ASIProductUpload" / "Client" / "asi_value_aliases.json"
if sys.platform == "darwin":  # pragma: no cover - 与 tools.client_storage_base 保持一致
    ALIASES_FILE = Path.home() / "Library" / "Application Support" / "ASIProductUpload" / "Client" / "asi_value_aliases.json"

_RUNTIME_CACHE: dict = {"mtime": None, "data": {}}


def runtime_aliases() -> dict:
    """读盘上自动学到的别名；文件变了才重读。"""
    path = Path(ALIASES_FILE)
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return {}
    if _RUNTIME_CACHE["mtime"] == mtime:
        return _RUNTIME_CACHE["data"]
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception:
        raw = {}
    data = {}
    if isinstance(raw, dict):
        for group, table in raw.items():
            if isinstance(table, dict):
                cleaned = {norm(old): str(new) for old, new in table.items() if str(old or "").strip()}
                if cleaned:
                    data[str(group).strip().lower()] = cleaned
    _RUNTIME_CACHE["mtime"] = mtime
    _RUNTIME_CACHE["data"] = data
    return data


def aliases_for(group: str) -> dict[str, str]:
    """取某一组的别名表（硬编码的历史改名 + 自动学到的，后者优先）。"""
    key = str(group or "").strip().lower()
    merged = dict(ALIASES.get(key, {}))
    merged.update(runtime_aliases().get(key, {}))
    return merged


def resolve(group: str, value: object) -> str:
    """旧值 -> 现行值；不是旧值就返回空串。改名链最多跟 5 跳。"""
    aliases = aliases_for(group)
    key = norm(value)
    result = ""
    for _ in range(5):
        target = aliases.get(key)
        if not target:
            break
        result = target
        key = norm(target)
    return result


def hint(group: str, value: object) -> str:
    """给报错用的一句话；没有别名返回空串。"""
    target = resolve(group, value)
    if not target:
        return ""
    return f"ASI 已改名为 '{target}'，请改用新名称"


# 被 ASI 彻底删掉、没有新名称可回落的取值（Code 也已经不在接口里了）
REMOVED_VALUES = {
    "product_type": ("Holiday & Religious Items", "Other"),
}

_REMOVED_INDEX: dict[str, set] = {
    str(group): {norm(item) for item in values}
    for group, values in REMOVED_VALUES.items()
}


def is_removed(group: str, value: object) -> bool:
    """该值是不是已被 ASI 彻底删掉。"""
    return norm(value) in _REMOVED_INDEX.get(str(group or "").strip().lower(), set())


def removed_hint(group: str, value: object) -> str:
    """被删掉的值给一句可执行的话；不是删掉的值返回空串。"""
    if not is_removed(group, value):
        return ""
    return "该项已从 ASI 下线，页面上已经选不到，请改用现有的产品类型"
