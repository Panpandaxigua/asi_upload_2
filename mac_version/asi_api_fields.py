# -*- coding: utf-8 -*-
"""Read the ASI field/option definitions from the ASI HTTP API.

The legacy updater (``AsiBot.collect_optional_field_registry``) reads whatever the
Knockout SPA happens to have rendered: it guesses labels from neighbouring DOM
nodes, derives keys from ``data-bind`` expressions, and has to reload page
templates to see tabs the operator never opened. That is where the reported field
"差错" comes from - a renamed label, a collapsed panel or a slow render silently
changes the registry.

The API carries the authoritative definition instead:

* ``GET /api/api/lookup/criteria_list`` - every product criteria code ASI accepts,
  with its type, display name and capability flags.
* ``GET /api/api/lookup/criteria?code=XX`` - the allowed values of one criteria.
* ``GET /api/api/lookup/<dictionary>`` - the plain lookup dictionaries
  (product types, themes, colours, materials, ...).
* ``GET /api/api/Product/{id}`` - an existing product, used to confirm that a
  criteria set or scalar field really is present on a product.

``build_field_registry`` returns the same capture shape that
``asi_field_sync.install_field_registry`` already consumes, so the cache format,
diffing and atomic write stay unchanged; the API path simply produces a stable,
traceable source for it.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from loguru import logger

from tools import safe_str


API_ROOT = "/api/api/"
CRITERIA_LIST_URL = API_ROOT + "lookup/criteria_list"
CRITERIA_URL = API_ROOT + "lookup/criteria?code={code}"
PRODUCT_URL = API_ROOT + "Product/{product_id}"

CATALOG_FILE = Path(__file__).with_name("asi_field_catalog.json")

# asi_options.json group -> (lookup path, value shape)
OPTION_LOOKUPS = {
    "product_type": ("lookup/product_types", "display"),
    "product_theme": ("lookup/themes", "themes"),
    "country": ("lookup/countries", "display"),
    "item_packaging": ("lookup/packaging", "value"),
    "product_color": ("lookup/colors", "colors"),
    "material": ("lookup/materials", "code_value"),
    "imprint_method": ("lookup/imprint_methods", "code_value"),
    "select_size": ("lookup/sizes", "size_codes"),
    "imprint_location": ("lookup/criteria?code=IMLO", "criteria_values"),
    "artwork_information": ("lookup/criteria?code=ARTW", "criteria_values"),
    "shape": ("lookup/shapes", "value"),
    "personalization_methods": ("lookup/personalization_methods", "code_value"),
    "category": ("lookup/product_categories", "category_name"),
}
DISCOUNT_URL = "lookup/discount_rates?q=s"

# 需要「旧文案 -> 新文案」自动学习的组：只有 Code 稳定、文案会变的组才有意义。
# ASI 改名时 Code 不变，所以拿两次接口快照的「文案->Code」对照表就能自动推出别名。
CODE_MAP_GROUPS = {"product_type"}

# A criteria's allowed values are what the product page offers for that row. For
# the criteria that also live in a plain lookup dictionary, the dictionary holds
# the operator-facing labels (the criteria payload exposes internal SetCodeValue
# ids), so the dictionary wins and the criteria payload is the fallback.
CRITERIA_DICTIONARIES = {
    "PRCL": "product_color",
    "COLR": "product_color",
    "MTRL": "material",
    "SHAP": "shape",
    "THEM": "product_theme",
    "IMMD": "imprint_method",
    "PCKG": "item_packaging",
    "IMLO": "imprint_location",
    "ARTW": "artwork_information",
    "PERS": "personalization_methods",
}

PRICE_CODE_ALIASES = {
    "P": "A", "Q": "B", "R": "C", "S": "D", "T": "E",
    "U": "F", "V": "G", "W": "H", "X": "I", "Y": "J", "Z": "K",
}

# criteria code -> field type used by the registry
MULTI_VALUE_CODES = {"PRCL", "MTRL", "SHAP", "IMMD", "PERS", "ARTW", "PCKG", "IMCL", "ADCL", "ADLN"}
TEXT_CODES = {"IMLO", "IMSZ", "TDNM"}
MEASURE_CODES = {"DIMS", "SDIM", "SHES", "SHWT", "ITWT", "PRTM", "RUSH", "SDRU", "SVWT", "CAPS"}


def load_catalog(path=None):
    """Load the bundled API field catalog (module/label/api path per field)."""
    source = Path(path) if path else CATALOG_FILE
    data = json.loads(source.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("fields"), list):
        raise ValueError(f"ASI 字段目录文件格式不正确: {source}")
    return data


def _names_from_groups(definition):
    """``CodeValue`` names inside ``CodeValueGroups`` of one lookup definition.

    Colours, materials and sizes group their values (a colour family holds its
    shades); the group's own name is only used when it has no values of its own and
    is not an internal ``$``-prefixed group.
    """
    names = []
    for group in definition.get("CodeValueGroups") or []:
        if not isinstance(group, dict):
            continue
        for item in group.get("SetCodeValues") or []:
            if isinstance(item, dict):
                value = safe_str(item.get("CodeValue"))
                if value:
                    names.append(value)
        if not group.get("SetCodeValues"):
            display = safe_str(group.get("DisplayName") or group.get("Description"))
            code = safe_str(group.get("Code"))
            if display and not code.startswith("$"):
                names.append(display)
    return names


def _definitions(payload):
    if isinstance(payload, dict):
        return [payload]
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    return []


def _values_from_criteria_def(payload):
    """Every allowed value of a criteria/dictionary payload.

    Handles both shapes ASI actually returns: values nested under
    ``CodeValueGroups`` (colours, materials, sizes) and values sitting directly on
    the definition (themes returns one definition with 133 ``SetCodeValues``).
    """
    result = []
    for definition in _definitions(payload):
        result.extend(_names_from_groups(definition))
        for item in definition.get("SetCodeValues") or []:
            if isinstance(item, dict):
                value = safe_str(item.get("CodeValue"))
                if value:
                    result.append(value)
    return result


def _dedupe(values):
    result, seen = [], set()
    for raw in values:
        value = safe_str(raw)
        marker = value.casefold()
        if value and marker not in seen:
            seen.add(marker)
            result.append(value)
    return result


def _extract_options(payload, shape):
    objects = _definitions(payload)
    if shape in ("criteria_values", "size_codes", "themes"):
        return _dedupe(_values_from_criteria_def(payload))
    if shape == "colors":
        # A colour family ("BLUE") and its shades ("Medium Blue") are both accepted by
        # the page, so both are offered; the shade carries the value id ASI stores.
        names = []
        for family in objects:
            family_name = safe_str(family.get("DisplayName") or family.get("Description"))
            if family_name:
                names.append(family_name)
            names.extend(_names_from_groups(family))
            names.extend(safe_str(item.get("CodeValue"))
                         for item in family.get("SetCodeValues") or []
                         if isinstance(item, dict))
        return _dedupe(names)
    if shape == "price_code":
        return _dedupe(_price_codes(objects))
    if shape == "category_name":
        names = []
        for item in objects:
            if item.get("IsSuppressed"):
                continue
            names.append(
                safe_str(item.get("Name") or item.get("DisplayName") or item.get("Description"))
            )
        return _dedupe(names)
    if shape == "value":
        return _dedupe(safe_str(item.get("Value")) for item in objects)
    if shape == "display":
        return _dedupe(
            safe_str(item.get("DisplayName") or item.get("Description"))
            for item in objects
        )
    # code_value (default): the flat {ID, CodeValue} lists, with grouped payloads
    # (materials) falling back to their group values or the entry's display name.
    names = []
    for item in objects:
        direct = safe_str(item.get("CodeValue"))
        if direct:
            names.append(direct)
            continue
        grouped = _values_from_criteria_def(item)
        if grouped:
            names.extend(grouped)
        else:
            names.append(safe_str(item.get("DisplayName") or item.get("Description")))
    return _dedupe(names)


def _code_of(item, shape):
    """一条 definition 的 Code；不同 lookup 形态把 Code 放在不同键上。"""
    if shape == "value":
        return safe_str(item.get("Key"))
    if shape in ("criteria_values", "size_codes", "themes"):
        return safe_str(item.get("Code"))
    return safe_str(item.get("Code")) or safe_str(item.get("CodeValueGroupCode"))


def _extract_code_map(payload, shape):
    """候选值 -> Code 的对照表，用来发现「同一个 Code 被改名」。

    只有 ``CODE_MAP_GROUPS`` 里的组会用到它：ASI 改名时 Code 不变，靠这个对照
    才能自动把旧文案记成别名，而不是每次都要人工补表。
    """
    result = {}
    for item in _definitions(payload):
        if shape == "colors":
            family_code = _code_of(item, shape)
            family_name = safe_str(item.get("DisplayName") or item.get("Description"))
            if family_code and family_name:
                result[family_name] = family_code
            for group in item.get("CodeValueGroups") or []:
                if not isinstance(group, dict):
                    continue
                group_code = safe_str(group.get("Code"))
                for value in group.get("SetCodeValues") or []:
                    if isinstance(value, dict) and group_code:
                        name = safe_str(value.get("CodeValue"))
                        if name:
                            result[name] = group_code
            continue
        code = _code_of(item, shape)
        if not code:
            continue
        if shape == "value":
            label = safe_str(item.get("Value"))
        elif shape == "criteria_values":
            label = safe_str(item.get("CodeValue")) or safe_str(item.get("DisplayName"))
        else:
            label = (
                safe_str(item.get("DisplayName"))
                or safe_str(item.get("Description"))
                or safe_str(item.get("CodeValue"))
                or safe_str(item.get("Value"))
            )
        if label:
            result[label] = code
    return result


def _price_codes(objects):
    values = []
    for item in objects:
        if not isinstance(item, dict):
            continue
        code = safe_str(item.get("IndustryDiscountCode"))
        if not code:
            continue
        try:
            percent = int(round(float(item.get("DiscountPercent", 0)) * 100))
        except (TypeError, ValueError):
            continue
        display = f"{PRICE_CODE_ALIASES[code]}/{code}" if code in PRICE_CODE_ALIASES else code
        values.append(f"{display} {percent}%")
    return values


class AsiApiFieldSource:
    """Thin wrapper around ``AsiBot.api_request`` with per-call failure accounting."""

    def __init__(self, bot):
        self.bot = bot
        self.failures = []
        self.calls = 0

    def get(self, path, required=False):
        url = path if path.startswith("/") else API_ROOT + path
        self.calls += 1
        try:
            return self.bot.api_request("GET", url)
        except Exception as exc:
            self.failures.append(f"{url}: {exc}")
            logger.warning(f"字段更新：接口读取失败 {url}: {exc}")
            if required:
                raise RuntimeError(f"ASI 接口不可用 {url}: {exc}") from exc
            return None

    # ---- authoritative definitions -------------------------------------
    def criteria_list(self):
        payload = self.get(CRITERIA_LIST_URL, required=True)
        if not isinstance(payload, list) or not payload:
            raise RuntimeError("ASI criteria_list 接口没有返回字段定义。")
        return [item for item in payload if isinstance(item, dict) and item.get("Code")]

    def criteria_values_payload(self, code):
        """Raw ``lookup/criteria?code=`` payload, as ``AsiDtoWriter`` needs it."""
        return self.get(CRITERIA_URL.format(code=code))

    def dictionary_payload(self, name):
        """Raw ``lookup/{name}`` payload (colors, materials, ...) for value ids."""
        return self.get(f"{API_ROOT}lookup/{name}")

    def criteria_values(self, code):
        payload = self.criteria_values_payload(code)
        return _dedupe(_values_from_criteria_def(payload))

    def product(self, product_id):
        if not product_id:
            return None
        payload = self.get(PRODUCT_URL.format(product_id=safe_str(product_id)))
        return payload if isinstance(payload, dict) else None

    # ---- option catalog -------------------------------------------------
    def option_catalog(self, criteria_codes=None):
        catalog = {}
        for key, (path, shape) in OPTION_LOOKUPS.items():
            payload = self.get(path)
            values = _extract_options(payload, shape)
            if values:
                catalog[key] = values
                logger.info(f"字段更新：{key} 由接口 {path} 返回 {len(values)} 个候选值。")
            if key in CODE_MAP_GROUPS:
                mapping = _extract_code_map(payload, shape)
                if mapping:
                    catalog.setdefault("_code_map", {})[key] = mapping
        rates = _extract_options(self.get(DISCOUNT_URL), "price_code")
        if rates:
            catalog["price_code"] = rates
            catalog["setup_charge_code"] = list(rates)
            logger.info(f"字段更新：price_code 由接口返回 {len(rates)} 个折扣码。")
        if criteria_codes:
            catalog["_criteria_options"] = {
                code: self.criteria_values(code) for code in criteria_codes
            }
        return catalog


def _field_type(code, criteria_type, has_options):
    if code in MEASURE_CODES:
        return "measure"
    if code in TEXT_CODES:
        return "text"
    if code in MULTI_VALUE_CODES:
        return "multiselect"
    if code == "LMIN":
        return "select"
    if has_options:
        return "select"
    if criteria_type in {"SIZE", "COLR", "MTRL", "SHAP", "IMMD", "THEM", "ORGN"}:
        return "multiselect"
    return "text"


def _scalar_type(api_path, label):
    text = f"{api_path} {label}".lower()
    if "date" in text:
        return "date"
    if "flag" in text or api_path.endswith("Flag"):
        return "boolean"
    if "price" in text or "cost" in text or "percent" in text:
        return "number"
    return "text"


def _criteria_api_path(code):
    return f"ProductConfigurations[0].ProductCriteriaSets[CriteriaCode={code}]"


def _options_for(dictionary, code, option_catalog, criteria_options):
    """Candidate labels for one field: dictionary first, criteria payload second."""
    values = []
    if dictionary and isinstance(option_catalog, dict):
        values = [safe_str(item) for item in option_catalog.get(dictionary) or [] if safe_str(item)]
    if not values:
        values = [safe_str(item) for item in (criteria_options or {}).get(code) or [] if safe_str(item)]
    return _dedupe(values)


def _options_source(dictionary, code, option_catalog):
    if dictionary and isinstance(option_catalog, dict) and option_catalog.get(dictionary):
        return f"asi-api:{dictionary}"
    return f"asi-api:criteria?code={code}"


def build_field_registry(bot, catalog=None, template_product_id=None, option_catalog=None):
    """Build a field capture from the ASI API instead of the rendered pages.

    Returns a dict accepted by ``asi_field_sync.install_field_registry``; every
    field carries the API coordinates it came from so the cache stays auditable.
    """
    catalog = catalog or load_catalog()
    source = AsiApiFieldSource(bot)
    definitions = source.criteria_list()
    live_codes = [safe_str(item.get("Code")) for item in definitions]
    by_code = {safe_str(item.get("Code")): item for item in definitions}

    if option_catalog is None:
        option_catalog = source.option_catalog(live_codes)
    option_catalog = dict(option_catalog or {}) if isinstance(option_catalog, dict) else {}
    criteria_options = option_catalog.pop("_criteria_options", {}) or {}

    product_json = source.product(template_product_id)
    present_codes = set()
    if isinstance(product_json, dict):
        present_codes = {
            safe_str(criteria.get("CriteriaCode"))
            for config in product_json.get("ProductConfigurations") or []
            if isinstance(config, dict)
            for criteria in config.get("ProductCriteriaSets") or []
            if isinstance(criteria, dict)
        }

    fields = {}
    added, retired = [], []

    # 1) fields known from the catalog, verified against the live criteria list
    for entry in catalog.get("fields") or []:
        key = safe_str(entry.get("key"))
        if not key:
            continue
        code = safe_str(entry.get("code"))
        field = {
            "key": key,
            "module": safe_str(entry.get("module")) or "other",
            "label": safe_str(entry.get("label")),
            "type": _scalar_type(safe_str(entry.get("api_path")), safe_str(entry.get("label"))),
            "api_path": safe_str(entry.get("api_path")),
            "kind": safe_str(entry.get("kind")) or "scalar",
            "source": "asi-api:catalog",
            "integration": safe_str(entry.get("integration")),
        }
        if entry.get("labels"):
            field["labels"] = [safe_str(item) for item in entry["labels"] if safe_str(item)]
        if entry.get("api_paths"):
            field["api_paths"] = [safe_str(item) for item in entry["api_paths"] if safe_str(item)]
        if entry.get("row_ids"):
            field["row_ids"] = [safe_str(item) for item in entry["row_ids"] if safe_str(item)]
        dictionary = safe_str(entry.get("dict_name")) or CRITERIA_DICTIONARIES.get(code, "")
        if dictionary:
            field["dict_name"] = dictionary
            values = _options_for(dictionary, code, option_catalog, criteria_options)
            if values:
                field["options"] = values
                field["options_source"] = _options_source(dictionary, code, option_catalog)
        if code:
            definition = by_code.get(code)
            if not definition:
                retired.append(code)
                continue  # ASI no longer accepts this criteria code
            field["code"] = code
            field["criteria_type"] = safe_str(definition.get("CriteriaTypeCode"))
            field["api_path"] = _criteria_api_path(code)
            field["type"] = _field_type(code, field["criteria_type"], bool(field.get("options")))
            field["required"] = bool(definition.get("IsFlag"))
            field["display_sequence"] = definition.get("DisplaySequence")
            field["source"] = "asi-api:criteria_list"
            if criteria_options.get(code):
                field["criteria_option_count"] = len(criteria_options[code])
            if present_codes:
                field["present_in_product"] = code in present_codes
        if product_json is not None and not code:
            root = re.split(r"[.\[]", field["api_path"], maxsplit=1)[0]
            if root:
                field["present_in_product"] = root in product_json
        fields[key] = field

    # 2) criteria the catalog only knows as metadata (no field row yet)
    known_codes = {safe_str(item.get("code")) for item in catalog.get("fields") or [] if item.get("code")}
    type_modules = catalog.get("criteria_type_modules") or {}
    metadata = catalog.get("criteria") or {}
    catalogued = []
    for code in live_codes:
        if code in known_codes:
            continue
        definition = by_code[code]
        criteria_type = safe_str(definition.get("CriteriaTypeCode"))
        entry = metadata.get(code) or {}
        module = safe_str(entry.get("module")) or type_modules.get(criteria_type) or "other"
        key = safe_str(entry.get("key")) or f"{module}:{code}"
        if key in fields:
            continue
        dictionary = CRITERIA_DICTIONARIES.get(code, "")
        values = _options_for(dictionary, code, option_catalog, criteria_options)
        field = {
            "key": key,
            "module": module,
            "label": safe_str(
                definition.get("DisplayName") or definition.get("Description")
                or entry.get("label") or code
            ),
            "type": _field_type(code, criteria_type, bool(values)),
            "code": code,
            "criteria_type": criteria_type,
            "api_path": _criteria_api_path(code),
            "kind": "criteria",
            "required": bool(definition.get("IsFlag")),
            "display_sequence": definition.get("DisplaySequence"),
        }
        if entry:
            field["source"] = "asi-api:criteria_list"
            field["labels"] = [safe_str(entry.get("label"))] if entry.get("label") else []
        else:
            field["source"] = "asi-api:criteria_list:new"
            field["status"] = "new"
        if dictionary:
            field["dict_name"] = dictionary
        if values:
            field["options"] = values
            field["options_source"] = _options_source(dictionary, code, option_catalog)
        if present_codes:
            field["present_in_product"] = code in present_codes
        fields[key] = field
        (catalogued if entry else added).append(code)

    if not fields:
        raise RuntimeError("ASI 接口没有返回任何字段定义；本次不覆盖现有缓存。")

    capture = {
        "source_url": "asi-api:/api/api/lookup/criteria_list",
        "source_scripts": [],
        "scan_mode": "asi_api_criteria",
        "scanned_routes": [],
        "api_calls": source.calls,
        "api_failures": list(source.failures),
        "criteria_count": len(live_codes),
        "new_criteria_codes": added,
        "catalogued_criteria_codes": catalogued,
        "retired_criteria_codes": sorted(set(retired)),
        "product_checked": bool(product_json),
        "fields": list(fields.values()),
        "_option_catalog": option_catalog if isinstance(option_catalog, dict) else {},
    }
    logger.info(
        f"字段更新：接口返回 {len(live_codes)} 个 criteria、{len(fields)} 个字段；"
        f"新增 {len(added)}，目录补全 {len(catalogued)}，ASI 已下线 {len(set(retired))}。"
    )
    return capture


def describe_registry(capture):
    """One-line human summary of an API field capture."""
    if not isinstance(capture, dict):
        return "字段来源：未知"
    failures = len(capture.get("api_failures") or [])
    return (
        f"字段来源：ASI 接口（criteria {capture.get('criteria_count', 0)} 个，"
        f"字段 {len(capture.get('fields') or [])} 个，新增 {len(capture.get('new_criteria_codes') or [])}，"
        f"目录补全 {len(capture.get('catalogued_criteria_codes') or [])}，"
        f"下线 {len(capture.get('retired_criteria_codes') or [])}，失败调用 {failures}）"
    )


def main(argv=None):
    import sys

    argv = list(sys.argv[1:] if argv is None else argv)
    catalog = load_catalog()
    if "--live" in argv:
        from asi_bot import AsiBot

        bot = AsiBot(
            asi_id=os.environ.get("ASI_NUMBER", ""),
            username=os.environ.get("ASI_USERNAME", ""),
            password=os.environ.get("ASI_PASSWORD", ""),
        )
        try:
            bot.start_browser()
            if not bot.login():
                raise RuntimeError("ASI 登录失败。")
            capture = build_field_registry(bot)
            print(json.dumps({k: v for k, v in capture.items() if k != "fields"},
                             ensure_ascii=False, indent=2))
            print(describe_registry(capture))
        finally:
            bot.close()
        return 0
    print(f"字段目录: {CATALOG_FILE}")
    print(f"字段数: {catalog.get('field_count')}  criteria 数: {catalog.get('criteria_count')}")
    modules = {}
    for entry in catalog.get("fields") or []:
        modules[entry.get("module")] = modules.get(entry.get("module"), 0) + 1
    for module, count in sorted(modules.items()):
        print(f"  {module:<14} {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
