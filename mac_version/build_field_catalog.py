import json, re, collections
from pathlib import Path

REF = Path(r"D:\pyscripts_ys\asi_api_version")
matrix = json.loads((REF / "docs" / "ASI_字段上传能力对照表.json").read_text(encoding="utf-8"))
criteria = json.loads((REF / "runs" / "lookup" / "criteria_list.json").read_text(encoding="utf-8"))

MODULES = {
    "Basic Details 基础信息": ("basic_details", "Basic Details 基础信息"),
    "Attributes 产品属性": ("attributes", "Attributes 产品属性"),
    "Imprinting 印刷定制": ("imprint", "Imprinting 印刷定制"),
    "Pricing 价格": ("pricing", "Pricing 价格"),
    "Media 图片与视频": ("media", "Media 图片与视频"),
    "SKU 属性组合编号": ("sku", "SKU 属性组合编号"),
    "Availability 可订购组合": ("availability", "Availability 可订购组合"),
    "Summary 汇总与操作": ("summary", "Summary 汇总与操作"),
}
CUT = ("（", "；", "→", "=", "\n")
DICT_HINTS = [
    ("ProductTypeCode", "product_type"), ("Theme", "product_theme"), ("TaxCode", "tax_code"),
    ("PriceUnit", "price_unit"), ("InventoryStatusCode", "inventory_status"),
    ("UpchargeType", "upcharge_type"), ("CurrencyCode", "currency"),
    ("ShipperBillsByCode", "shipper_bills"), ("OriginCode", "origin"),
    ("CountryCode", "country"), ("MarketSegmentCode", "market_segment"),
]

def clean(text):
    text = str(text or "").strip()
    for marker in CUT:
        idx = text.find(marker)
        if idx > 0:
            text = text[:idx]
    return text.strip().strip(",/").strip()

def criteria_code(path):
    m = re.search(r"CS\(([A-Z]{4})\)", path)
    return m.group(1) if m else ""

def kind_for(path):
    if re.search(r"CS\([A-Z]{4}\)", path): return "criteria"
    if "PriceGrids" in path: return "pricing"
    if "ProductKeywords" in path: return "keywords"
    if "SelectedProductCategories" in path: return "categories"
    if "ProductRelationSkus" in path: return "sku"
    if "ProductMedia" in path or "product_image" in path: return "media"
    if "Relationships" in path: return "availability"
    if "Flag" in path: return "boolean"
    return "scalar"

merged = collections.OrderedDict()
for row in matrix["rows"]:
    module, module_label = MODULES[row["module"]]
    path = clean(row["request"])
    code = criteria_code(row["request"])
    key = f"{module}:{code or path}"
    label = row["page"].strip()
    if key not in merged:
        entry = {
            "key": key, "module": module, "module_label": module_label,
            "label": label, "labels": [label], "api_path": path, "api_paths": [path],
            "kind": kind_for(row["request"]), "integration": row["integration"].strip(),
            "row_ids": [row["id"]],
        }
        if code: entry["code"] = code
        for hint, name in DICT_HINTS:
            if hint in path:
                entry["dict_name"] = name
                break
        merged[key] = entry
    else:
        entry = merged[key]
        if label not in entry["labels"]: entry["labels"].append(label)
        if path not in entry["api_paths"]: entry["api_paths"].append(path)
        entry["row_ids"].append(row["id"])
        if len(entry["labels"]) > 1:
            entry["label"] = " / ".join(entry["labels"][:3])

by_code = collections.defaultdict(collections.Counter)
for entry in merged.values():
    if entry.get("code"):
        by_code[entry["code"]][entry["module"]] += 1

TYPE_FALLBACK = {
    "SIZE": "attributes", "COLR": "attributes", "MTRL": "attributes", "SHAP": "attributes",
    "IMPR": "imprint", "PRTM": "imprint", "IMSZ": "imprint", "IMMD": "imprint",
    "LMIN": "pricing", "SHIP": "basic_details", "PROD": "basic_details",
    "ORGN": "basic_details", "THEM": "basic_details", "TDNM": "basic_details",
    "FOBP": "basic_details", "SIND": "basic_details", "EVEN": "basic_details",
}
criteria_meta = {}
for item in criteria:
    code = item["Code"]
    modules = by_code.get(code) or collections.Counter()
    module = modules.most_common(1)[0][0] if modules else TYPE_FALLBACK.get(item["CriteriaTypeCode"], "other")
    criteria_meta[code] = {
        "key": f"{module}:{code}", "module": module,
        "label": item.get("DisplayName") or item.get("Description") or code,
        "criteria_type": item["CriteriaTypeCode"],
        "criteria_type_label": item.get("CriteriaTypeDescription") or "",
        "display_sequence": item.get("DisplaySequence"),
        "default_price_grid_sub_type": item.get("DefaultPriceGridSubTypeCode"),
        "is_flag": bool(item.get("IsFlag")),
        "allow_base_price": bool(item.get("IsAllowBasePrice")),
        "allow_upcharge": bool(item.get("IsAllowUpcharge")),
        "allow_sku": bool(item.get("IsAllowSku")),
        "allow_availability": bool(item.get("IsAllowAvailability")),
        "media_assignment": bool(item.get("IsMediaAssignmentAllowed")),
        "product_number_assignment": bool(item.get("IsProductNumberAssignmentAllowed")),
    }

catalog = {
    "schema_version": 1,
    "source": "asi_api_version/docs/ASI_字段上传能力对照表.json + runs/lookup/criteria_list.json",
    "modules": {key: label for key, label in MODULES.values()},
    "field_count": len(merged),
    "criteria_count": len(criteria),
    "criteria_type_modules": TYPE_FALLBACK,
    "fields": list(merged.values()),
    "criteria": criteria_meta,
}
Path("asi_field_catalog.json").write_text(json.dumps(catalog, ensure_ascii=False, indent=2), encoding="utf-8")
print("fields", len(merged), "criteria", len(criteria), "bytes", Path("asi_field_catalog.json").stat().st_size)
for key in ("attributes:PRCL", "attributes:SDIM", "imprint:IMLO", "basic_details:THEM", "pricing:PriceGrids[].Prices[].NetCost"):
    e = merged.get(key)
    print(key, "->", e["label"] if e else "MISSING", "|", e["api_path"] if e else "")
