"""ASI 接口字段源（asi_api_fields）的离线回归测试。

用参考项目 runs/lookup 里落盘的接口响应当夹具，不联网、不启动浏览器，
验证三件事：
1. criteria_list 能产出完整字段注册表，每个字段都带 API 坐标；
2. 接口多出来的 criteria 会被标成新增、接口没有的会被标成下线；
3. 注册表落盘后能给出具体差异（哪个字段的哪个属性变了）。

夹具目录可用 ASI_LOOKUP_FIXTURES 指向别处；找不到就跳过。
"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from asi_api_fields import build_field_registry, load_catalog  # noqa: E402
from asi_field_sync import (  # noqa: E402
    field_registry_changes,
    install_field_registry,
    normalize_field_registry,
)

FIXTURES = Path(
    os.environ.get("ASI_LOOKUP_FIXTURES")
    or Path(r"D:\pyscripts_ys\asi_api_version\runs\lookup")
)


class FakeApiBot:
    """最小 AsiBot 替身：把 /api/api/... 请求映射到落盘的 json 夹具。"""

    def __init__(self, root, drop_codes=(), extra_codes=()):
        self.root = Path(root)
        self.drop_codes = set(drop_codes)
        self.extra_codes = list(extra_codes)
        self.requests = []

    def api_request(self, method, url):
        self.requests.append((method, url))
        name = url.split("?", 1)[0].rstrip("/").rsplit("/", 1)[-1]
        if name == "criteria":
            code = url.split("code=", 1)[-1].split("&", 1)[0]
            path = self.root / f"criteria_{code}.json"
        else:
            path = self.root / f"{name}.json"
        if not path.exists():
            raise RuntimeError(f"HTTP 404 for {url}")
        payload = json.loads(path.read_text(encoding="utf-8"))
        if name == "criteria_list":
            payload = [item for item in payload if item.get("Code") not in self.drop_codes]
            payload = payload + list(self.extra_codes)
        return payload


def _fixtures_ready():
    return (FIXTURES / "criteria_list.json").exists() and (ROOT / "asi_field_catalog.json").exists()


@unittest.skipUnless(_fixtures_ready(), f"缺少接口夹具目录: {FIXTURES}")
class ApiFieldRegistryTests(unittest.TestCase):
    def setUp(self):
        self.catalog = load_catalog()

    # ---- 1. 注册表结构 -------------------------------------------------
    def test_registry_is_built_from_criteria_list(self):
        bot = FakeApiBot(FIXTURES)
        capture = build_field_registry(bot, catalog=self.catalog)
        fields = capture["fields"]

        self.assertEqual(capture["scan_mode"], "asi_api_criteria")
        self.assertTrue(capture["source_url"].startswith("asi-api:"))
        self.assertGreaterEqual(len(fields), self.catalog["field_count"])
        self.assertEqual(capture["new_criteria_codes"], [])
        self.assertEqual(capture["retired_criteria_codes"], [])
        # LMIN / EVEN / SIND 在字段目录里只有 criteria 元数据、没有字段行，
        # 接口有它们 -> 应当补全成字段，而不是误报成"新增"。
        self.assertEqual(sorted(capture["catalogued_criteria_codes"]), ["EVEN", "LMIN", "SIND"])
        # criteria_list 只该被读一次，其余都是 lookup / criteria 细节
        urls = [url for _, url in bot.requests]
        self.assertEqual(sum(1 for url in urls if "criteria_list" in url), 1)
        self.assertIn("_option_catalog", capture)

    def test_every_field_points_at_a_real_api_location(self):
        capture = build_field_registry(FakeApiBot(FIXTURES), catalog=self.catalog)
        for field in capture["fields"]:
            with self.subTest(key=field.get("key")):
                self.assertTrue(field.get("key"))
                self.assertTrue(field.get("label"))
                self.assertTrue(field.get("module"))
                self.assertTrue(field.get("api_path"), "字段缺少 API 路径")
                self.assertIn(field.get("source", ""), {
                    "asi-api:catalog", "asi-api:criteria_list", "asi-api:criteria_list:new",
                })
                if field.get("code"):
                    self.assertEqual(
                        field["api_path"],
                        f"ProductConfigurations[0].ProductCriteriaSets[CriteriaCode={field['code']}]",
                    )
                    self.assertIn("display_sequence", field)
                    self.assertTrue(field.get("criteria_type"))

    def test_option_groups_come_from_lookups(self):
        capture = build_field_registry(FakeApiBot(FIXTURES), catalog=self.catalog)
        catalog = capture["_option_catalog"]
        self.assertIn("product_color", catalog)
        self.assertIn("material", catalog)
        self.assertIn("price_code", catalog)
        self.assertTrue(any("%" in value for value in catalog["price_code"]))

        by_key = {field["key"]: field for field in capture["fields"]}
        prcl = by_key.get("attributes:PRCL")
        self.assertIsNotNone(prcl, "attributes:PRCL 应存在")
        self.assertEqual(prcl["dict_name"], "product_color")
        self.assertEqual(prcl["type"], "multiselect")
        self.assertEqual(len(prcl["options"]), len(catalog["product_color"]))
        self.assertEqual(prcl["options_source"], "asi-api:product_color")

    def test_option_groups_cover_nested_and_flat_lookup_shapes(self):
        """ASI 的 lookup 有四种真实形态，每一种都要抽全，不能只取顶层 DisplayName。"""
        catalog = build_field_registry(FakeApiBot(FIXTURES), catalog=self.catalog)["_option_catalog"]

        # themes.json：一个 General 定义，值全挂在顶层 SetCodeValues（133 条主题）
        self.assertGreaterEqual(len(catalog["product_theme"]), 100, "主题候选值应取自 SetCodeValues")
        self.assertIn("Racquetball", catalog["product_theme"])

        # colors.json：16 个色系 + 色系下的具体色名，两者页面都接受
        colors = catalog["product_color"]
        self.assertGreaterEqual(len(colors), 100, "颜色候选值应含色系下的具体色名")
        self.assertIn("BLUE", colors)          # 色系名
        self.assertIn("Medium Blue", colors)   # 具体色名

        # shapes.json / packaging.json 是 {Key, Value}
        self.assertGreaterEqual(len(catalog["shape"]), 1000, "形状候选值应取自 Value")
        self.assertIn("Accordion", catalog["shape"])
        self.assertIn("Banding", catalog["item_packaging"])

        # sizes.json：15 个尺码组，值挂在 CodeValueGroups 里
        self.assertGreaterEqual(len(catalog["select_size"]), 100)
        self.assertIn("OSFA", catalog["select_size"])

        # 分组结构也要能取到具体值（materials 每项一组一值）
        self.assertGreaterEqual(len(catalog["material"]), 50)
        self.assertIn("Polypropylene", catalog["material"])

    def test_failed_lookup_does_not_abort_the_registry(self):
        bot = FakeApiBot(FIXTURES)
        capture = build_field_registry(bot, catalog=self.catalog)
        # 夹具里没有 countries.json，这一路必然失败，但整体仍要产出
        failures = capture["api_failures"]
        self.assertTrue(any("countries" in item for item in failures), failures)
        self.assertGreater(len(capture["fields"]), 100)

    def test_product_dto_marks_present_criteria(self):
        class ProductBot(FakeApiBot):
            def api_request(self, method, url):
                if "/Product/" in url:
                    self.requests.append((method, url))
                    return {
                        "Name": "样本",
                        "ProductConfigurations": [{
                            "ProductCriteriaSets": [
                                {"CriteriaCode": "MTRL"}, {"CriteriaCode": "SHAP"},
                            ]
                        }],
                    }
                return super().api_request(method, url)

        capture = build_field_registry(
            ProductBot(FIXTURES), catalog=self.catalog, template_product_id=12345)
        self.assertTrue(capture["product_checked"])
        by_key = {field["key"]: field for field in capture["fields"]}
        self.assertTrue(by_key["attributes:MTRL"]["present_in_product"])
        self.assertFalse(by_key["attributes:PRCL"]["present_in_product"])

    # ---- 2. 新增 / 下线识别 --------------------------------------------
    def test_new_and_retired_criteria_are_reported(self):
        extra = {
            "Code": "ZZZZ",
            "Description": "Brand New Criteria",
            "DisplayName": "Brand New Criteria",
            "CriteriaTypeCode": "IMPR",
            "DisplaySequence": 99,
            "IsFlag": False,
        }
        bot = FakeApiBot(FIXTURES, drop_codes={"PRCL"}, extra_codes=[extra])
        capture = build_field_registry(bot, catalog=self.catalog)
        self.assertEqual(capture["new_criteria_codes"], ["ZZZZ"])
        self.assertEqual(capture["retired_criteria_codes"], ["PRCL"])
        keys = {field["key"] for field in capture["fields"]}
        self.assertNotIn("attributes:PRCL", keys)
        self.assertIn("imprint:ZZZZ", keys)
        new_field = next(f for f in capture["fields"] if f.get("code") == "ZZZZ")
        self.assertEqual(new_field["status"], "new")
        self.assertEqual(new_field["module"], "imprint")
        self.assertEqual(new_field["api_path"],
                         "ProductConfigurations[0].ProductCriteriaSets[CriteriaCode=ZZZZ]")

    # ---- 3. 落盘与差异 --------------------------------------------------
    def test_install_then_diff_reports_the_changed_attribute(self):
        capture = build_field_registry(FakeApiBot(FIXTURES), catalog=self.catalog)
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "asi_optional_fields.json"
            first = install_field_registry(capture, target)
            self.assertEqual(first["added"], len(capture["fields"]))
            self.assertEqual(first["change_details"]["changed_count"], 0)
            self.assertEqual(first["scan_mode"], "asi_api_criteria")

            mutated = json.loads(json.dumps(capture))
            original_label = next(f["label"] for f in mutated["fields"] if f["key"] == "attributes:MTRL")
            for field in mutated["fields"]:
                if field["key"] == "attributes:MTRL":
                    field["label"] = "Material（改名）"
            second = install_field_registry(mutated, target)
            self.assertEqual(second["changed"], 1)
            detail = second["change_details"]
            self.assertEqual(detail["changed_count"], 1)
            self.assertEqual(detail["changed"][0]["key"], "attributes:MTRL")
            self.assertEqual(
                detail["changed"][0]["changes"]["label"],
                [original_label, "Material（改名）"],
            )
            self.assertEqual(second["total"], first["total"])

    def test_registry_keeps_api_metadata_after_normalisation(self):
        capture = build_field_registry(FakeApiBot(FIXTURES), catalog=self.catalog)
        registry = normalize_field_registry(capture)
        self.assertEqual(registry["schema_version"], 2)
        self.assertEqual(registry["criteria_count"], len(
            [f for f in registry["fields"] if f.get("code")]))
        for name in ("api_calls", "api_failures", "product_checked",
                     "new_criteria_codes", "retired_criteria_codes"):
            self.assertIn(name, registry)
        sample = next(f for f in registry["fields"] if f["key"] == "pricing:PriceGrids[].Prices[].NetCost") \
            if any(f["key"].startswith("pricing:PriceGrids") for f in registry["fields"]) else registry["fields"][0]
        self.assertTrue(sample.get("api_path"))
        self.assertIn("kind", sample)


class RegistryDiffTests(unittest.TestCase):
    def test_diff_handles_empty_previous_registry(self):
        current = {"fields": [{"key": "a:1", "label": "A"}]}
        diff = field_registry_changes({}, current)
        self.assertEqual(diff["added"], ["a:1"])
        self.assertEqual(diff["removed"], [])
        self.assertEqual(diff["changed_count"], 0)

    def test_diff_reports_option_count_change(self):
        previous = {"fields": [{"key": "a:1", "options": ["x"]}]}
        current = {"fields": [{"key": "a:1", "options": ["x", "y"]}]}
        diff = field_registry_changes(previous, current)
        self.assertEqual(diff["changed"][0]["changes"]["options"], [1, 2])


if __name__ == "__main__":
    unittest.main(verbosity=2)
