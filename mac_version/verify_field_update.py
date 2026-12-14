# -*- coding: utf-8 -*-
"""字段更新自检：不需要登录，对比「机器上正在用的候选值缓存」与应有的规模。

用法（macOS）：
    python3 verify_field_update.py

它只读三个文件，不联网、不写任何东西：
    1. ~/Library/Application Support/ASIProductUpload/Client/asi_options.json        ← 上传校验真正读的缓存
    2. ~/Library/Application Support/ASIProductUpload/Client/asi_optional_fields.json ← 字段注册表
    3. 软件目录下的 asi_options.json                                                ← 内置基线

判读：某组显示 ✘ 表示这一组的候选值被截断了（典型是旧版页面抓取把分组里的具体值
丢掉了，例如尺码只剩 16 个尺码组、没有具体尺码），此时点一次「自动更新选填字段」即可
用接口重新拉全。
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent

# 每组候选值至少应有多少条（取实测值的一半左右，留出 ASI 以后增删的余量）
MINIMUM_COUNTS = {
    "product_theme": 100,
    "product_color": 100,
    "select_size": 100,
    "material": 50,
    "category": 500,
    "country": 200,
    "item_packaging": 10,
    "imprint_method": 10,
    "price_code": 10,
    "setup_charge_code": 10,
}


def config_dir() -> Path:
    """与软件本体一致：Windows 用 %LOCALAPPDATA%，macOS 用 Application Support。"""
    if str(APP_ROOT) not in sys.path:
        sys.path.insert(0, str(APP_ROOT))
    try:
        from tools import client_storage_base

        return client_storage_base() / "ASIProductUpload" / "Client"
    except Exception:  # noqa: BLE001 - 自检脚本，退回各平台默认位置
        if sys.platform == "darwin":
            base = Path.home() / "Library" / "Application Support"
        else:
            base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        return base / "ASIProductUpload" / "Client"


def load(path: Path):
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception as exc:  # noqa: BLE001 - 自检脚本，把问题打出来就行
        print(f"读取失败: {path} ({exc})")
        return None


def option_counts(document) -> dict:
    counts = {}
    if not isinstance(document, dict):
        return counts
    for key, value in document.items():
        if isinstance(value, dict) and isinstance(value.get("options"), list):
            counts[key] = len(value["options"])
    return counts


def main() -> int:
    cache_file = config_dir() / "asi_options.json"
    registry_file = config_dir() / "asi_optional_fields.json"
    bundled_file = APP_ROOT / "asi_options.json"

    print("=" * 72)
    print("  字段更新自检（不联网、不登录）")
    print("=" * 72)
    print(f"  机器上在用的候选值: {cache_file}")
    print(f"  字段注册表        : {registry_file}")
    print(f"  内置基线          : {bundled_file}")
    print()

    live = option_counts(load(cache_file))
    bundled = option_counts(load(bundled_file))
    if not live:
        print("  ! 没有读到候选值缓存；点一次「自动更新选填字段」才会生成。")
    else:
        print(f"  {'候选值组':<20}{'当前缓存':>10}{'内置基线':>10}   判定")
        print("  " + "-" * 66)
        problems = []
        for key in sorted(set(live) | set(bundled)):
            now = live.get(key, 0)
            base = bundled.get(key, 0)
            minimum = MINIMUM_COUNTS.get(key)
            if minimum is None:
                mark = "·"
            elif now >= minimum:
                mark = "✔"
            else:
                mark = "✘ 偏少，建议重新更新"
                problems.append(key)
            print(f"  {key:<20}{now:>10}{base:>10}   {mark}")
        print()
        if problems:
            print(f"  → {len(problems)} 组候选值明显不全：{', '.join(problems)}")
            print("     这些组会让 Excel 里的合法取值被判为非法，正是「字段有差错」的表现。")
            print("     打开软件点「自动更新选填字段」即可用 ASI 接口重新拉全。")
        else:
            print("  → 各组候选值规模正常。")

    cache_doc = load(cache_file)
    if isinstance(cache_doc, dict):
        retired = cache_doc.get("retired_options") or {}
        if retired:
            flat = ", ".join(f"{k}({len(v)})" for k, v in list(retired.items())[:8])
            print(f"\n  已退役的旧候选值 {sum(len(v) for v in retired.values())} 条：{flat}")
            print("     这些值 ASI 已不再接受，上传时会被拒绝；有别名对应的会自动落到新名称上。")
        else:
            print("\n  ✔ 缓存里没有退役的旧候选值。")
        pt = (cache_doc.get("product_type") or {}).get("options") or []
        if pt:
            try:
                from asi_value_aliases import resolve
            except Exception:
                resolve = None
            stale = [x for x in pt if isinstance(x, str) and resolve and resolve("product_type", x)]
            print(
                f"  product_type 共 {len(pt)} 项"
                + (
                    f"，其中 {len(stale)} 项是 ASI 已改名的旧文案（上传时按别名自动落到新名称）"
                    if stale
                    else "，没有旧文案残留"
                )
            )

    registry = load(registry_file)
    print()
    if not isinstance(registry, dict):
        print("  ! 还没有字段注册表；点一次「自动更新选填字段」生成。")
        return 0
    fields = registry.get("fields") or []
    scan_mode = registry.get("scan_mode") or "(旧版未记录)"
    schema = registry.get("schema_version")
    print(f"  字段注册表: schema v{schema}，{len(fields)} 个字段，来源 {scan_mode}")
    if schema != 2 or scan_mode != "asi_api_criteria":
        print("  ✘ 这份注册表是旧版页面抓取留下的（会把 UOM/Value 这类页面控件当成字段）。")
        noisy = [f.get("key") for f in fields if str(f.get("key", "")).endswith((":UOM", ":Value", ":Values"))]
        if noisy:
            print(f"     典型噪声字段 {len(noisy)} 个，例如：{', '.join(noisy[:6])}")
        print("     点一次「自动更新选填字段」后会换成 173 个按 CriteriaCode 定义的字段。")
    else:
        catalogued = registry.get("catalogued_criteria_codes") or []
        retired = registry.get("retired_criteria_codes") or []
        print(f"  ✔ 已是接口版注册表；criteria {registry.get('criteria_count', 0)} 条，"
              f"目录补全 {len(catalogued)}，下线 {len(retired)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
