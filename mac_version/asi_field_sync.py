# -*- coding: utf-8 -*-
"""Versioned cache for fields discovered directly from the ASI application."""

import hashlib
import json
import os
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path


REGISTRY_SCHEMA_VERSION = 2

# Field-level keys that only the API source produces; they are carried through
# verbatim so a cache written from the API stays auditable and diffable.
API_FIELD_KEYS = (
    "code",
    "criteria_type",
    "api_path",
    "api_paths",
    "labels",
    "dict_name",
    "kind",
    "integration",
    "options_source",
    "status",
    "row_ids",
)
REGISTRY_SOURCE_KEYS = (
    "api_calls",
    "api_failures",
    "criteria_count",
    "new_criteria_codes",
    "catalogued_criteria_codes",
    "retired_criteria_codes",
    "product_checked",
)


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _normalize_field(field):
    if not isinstance(field, dict):
        return None
    normalized = {
        "key": str(field.get("key") or "").strip(),
        "module": str(field.get("module") or "other").strip(),
        "label": str(field.get("label") or "").strip(),
        "type": str(field.get("type") or "text").strip().lower(),
    }
    for name in ("id", "name", "binding", "data_bind", "source"):
        value = str(field.get(name) or "").strip()
        if value:
            normalized[name] = value
    if "required" in field:
        normalized["required"] = bool(field["required"])
    for name in API_FIELD_KEYS:
        if name not in field:
            continue
        value = field[name]
        if isinstance(value, list):
            items = [str(item).strip() for item in value if str(item).strip()]
            if items:
                normalized[name] = items
        else:
            text = str(value or "").strip()
            if text:
                normalized[name] = text
    if field.get("display_sequence") is not None:
        normalized["display_sequence"] = field["display_sequence"]
    if "present_in_product" in field:
        normalized["present_in_product"] = bool(field["present_in_product"])
    options = field.get("options")
    if isinstance(options, list):
        normalized["options"] = [str(option).strip() for option in options if str(option).strip()]
    if not normalized["key"]:
        identity = normalized.get("id") or normalized.get("name") or normalized.get("binding") or normalized["label"]
        normalized["key"] = f"{normalized['module']}:{identity}" if identity else ""
    if not normalized["key"] or not (normalized["label"] or normalized.get("binding") or normalized.get("id")):
        return None
    return normalized


def normalize_field_registry(capture):
    if not isinstance(capture, dict):
        raise ValueError("ASI 字段抓取结果不是有效对象。")
    fields_by_key = {}
    for raw in capture.get("fields") or []:
        field = _normalize_field(raw)
        if field:
            fields_by_key[field["key"]] = field
    if not fields_by_key:
        raise ValueError("ASI 页面没有抓取到任何字段；为保护现有配置，本次不会覆盖缓存。")
    fields = [fields_by_key[key] for key in sorted(fields_by_key)]
    result = {
        "schema_version": REGISTRY_SCHEMA_VERSION,
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "source_url": str(capture.get("source_url") or ""),
        "source_scripts": sorted({str(item) for item in capture.get("source_scripts") or [] if item}),
        "scan_mode": str(capture.get("scan_mode") or ""),
        "scanned_routes": [str(item) for item in capture.get("scanned_routes") or [] if item],
        "field_count": len(fields),
        "fields": fields,
    }
    for name in REGISTRY_SOURCE_KEYS:
        if name not in capture:
            continue
        value = capture[name]
        if isinstance(value, list):
            result[name] = [str(item) for item in value if str(item)]
        elif isinstance(value, bool):
            result[name] = value
        else:
            result[name] = value
    result["fingerprint"] = hashlib.sha256(_canonical(fields).encode("utf-8")).hexdigest()
    return result


def _load_existing(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def field_registry_changes(previous, current, limit=20):
    """Explain what actually moved between two registries.

    Counts alone do not tell the operator why a product stopped uploading; the
    label / API path / option deltas do.
    """
    old = {f.get("key"): f for f in (previous or {}).get("fields") or [] if f.get("key")}
    new = {f.get("key"): f for f in (current or {}).get("fields") or [] if f.get("key")}
    added = sorted(set(new) - set(old))
    removed = sorted(set(old) - set(new))
    changed = []
    for key in sorted(set(old) & set(new)):
        before, after = old[key], new[key]
        if before == after:
            continue
        detail = {}
        for name in ("label", "module", "type", "api_path", "code", "required"):
            if before.get(name) != after.get(name):
                detail[name] = [before.get(name), after.get(name)]
        if (before.get("options") or []) != (after.get("options") or []):
            detail["options"] = [len(before.get("options") or []), len(after.get("options") or [])]
        changed.append({"key": key, "changes": detail})
    return {
        "added": added[:limit],
        "removed": removed[:limit],
        "changed": changed[:limit],
        "added_count": len(added),
        "removed_count": len(removed),
        "changed_count": len(changed),
    }


def install_field_registry(capture, target_path):
    """Validate, diff, and atomically install a live ASI field capture."""
    target = Path(target_path)
    current = normalize_field_registry(capture)
    previous = _load_existing(target)
    old_fields = {item.get("key"): item for item in previous.get("fields") or [] if item.get("key")}
    new_fields = {item["key"]: item for item in current["fields"]}
    old_keys, new_keys = set(old_fields), set(new_fields)
    changed = sum(old_fields[key] != new_fields[key] for key in old_keys & new_keys)

    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.tmp")
    temporary.write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporary, target)
    return {
        "path": str(target),
        "total": len(new_fields),
        "added": len(new_keys - old_keys),
        "removed": len(old_keys - new_keys),
        "changed": changed,
        "fingerprint": current["fingerprint"],
        "scan_mode": current.get("scan_mode", ""),
        "new_criteria_codes": current.get("new_criteria_codes") or [],
        "retired_criteria_codes": current.get("retired_criteria_codes") or [],
        "change_details": field_registry_changes(previous, current),
    }


def _value_marker(item):
    """候选值的比较标记：字符串不分大小写，其它类型按规范化 JSON。"""
    return _canonical(item).casefold() if isinstance(item, str) else _canonical(item)


def install_live_options(catalog, bundled_path, target_path):
    """Replace ASI lookup values in the bundled option/rule document with the live set.

    ASI 会改名/删值（例如产品类型 `Sports, Fitness, & Outdoors` 改成 `Sports & Fitness`）。
    以前这里是"旧值 + 新值"求并集，退役的旧值会永久留在候选里，校验放行、页面却不认，
    最终在建品时才失败。现在改成**以接口为准的替换**：接口返回非空就用接口值覆盖该组，
    被剔除的旧值单独记到 `retired_options`，只用于提示，不再参与校验。
    """
    if not isinstance(catalog, dict):
        raise ValueError("ASI 候选值抓取结果不是有效对象。")
    bundled = json.loads(Path(bundled_path).read_text(encoding="utf-8-sig"))
    merged = deepcopy(bundled)
    retired: dict[str, list] = {
        str(key): list(values or []) for key, values in (merged.get("retired_options") or {}).items()
    }
    updated_groups = 0
    updated_values = 0
    group_counts = {}
    retired_counts = {}
    for key, raw_values in catalog.items():
        if key not in merged or key == "validation_rules" or not isinstance(raw_values, list) or not raw_values:
            continue
        live_values = []
        seen = set()
        for raw in raw_values:
            value = raw if isinstance(raw, dict) else str(raw).strip()
            marker = _value_marker(value)
            if not value or marker in seen:
                continue
            seen.add(marker)
            live_values.append(value)
        if not live_values:
            continue

        existing_values = merged[key].get("options") or []
        live_markers = {_value_marker(item) for item in live_values}
        dropped = [item for item in existing_values if _value_marker(item) not in live_markers]
        merged[key]["options"] = live_values

        if dropped:
            previous = retired.get(key) or []
            previous_markers = {_value_marker(item) for item in previous}
            fresh = [item for item in dropped if _value_marker(item) not in previous_markers]
            if fresh:
                retired[key] = [*previous, *fresh]
            retired_counts[key] = len(dropped)

        updated_groups += 1
        updated_values += len(live_values)
        group_counts[key] = len(live_values)
    if not updated_groups:
        raise ValueError("ASI 没有返回可用于更新的候选值；现有配置未被覆盖。")
    if retired:
        merged["retired_options"] = retired

    target = Path(target_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.tmp")
    temporary.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporary, target)
    return {
        "options_path": str(target),
        "updated_groups": updated_groups,
        "updated_values": updated_values,
        "option_group_counts": group_counts,
        "retired_counts": retired_counts,
        "retired_values": sum(retired_counts.values()),
    }


# ---------------------------------------------------------------------------
# 自动学习「同一个 Code 的旧文案 -> 新文案」
# ---------------------------------------------------------------------------

def _load_json_file(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def _write_json_file(path, data):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporary, target)


def install_value_aliases(code_map, store_path, aliases_path):
    """把「同 Code 改名」记成别名，供老 Excel 的旧文案继续上传。

    ``code_map`` = ``{组: {文案: Code}}``，来自本次接口快照；``store_path`` 存上一次
    同结构的快照。两次快照里 Code 相同、文案不同的，就是 ASI 改过名的，写成
    ``{组: {旧文案: 新文案}}`` 落到 ``aliases_path``（运行时会自动加载）。

    首次运行只有快照、没有别名，属于正常情况。
    """
    if not isinstance(code_map, dict):
        raise ValueError("候选值对照表不是有效对象。")
    store = _load_json_file(store_path)
    learned = {}
    for group, labels in code_map.items():
        if not isinstance(labels, dict) or not labels:
            continue
        current = {str(label): str(code) for label, code in labels.items() if str(label or "").strip()}
        if not current:
            continue
        previous = store.get(group) if isinstance(store.get(group), dict) else {}
        for label, code in current.items():
            for old_label, old_code in previous.items():
                if old_code == code and old_label != label:
                    learned.setdefault(group, {})[old_label] = label
        store[group] = current

    merged = _load_json_file(aliases_path)
    added = 0
    for group, table in learned.items():
        existing = merged.get(group) if isinstance(merged.get(group), dict) else {}
        for old_label, new_label in table.items():
            if existing.get(old_label) != new_label:
                existing[old_label] = new_label
                added += 1
        merged[group] = existing

    _write_json_file(store_path, store)
    if learned:
        _write_json_file(aliases_path, merged)
    return {
        "store_path": str(store_path),
        "aliases_path": str(aliases_path),
        "learned_groups": {group: len(table) for group, table in learned.items()},
        "learned_values": added,
        "tracked_groups": sorted(store),
    }
