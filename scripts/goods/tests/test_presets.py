# -*- coding: utf-8 -*-
"""套装商品属性预置（attributes_preset）单测。"""
from __future__ import annotations

import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts" / "goods"))

import temu_publish_build as pb  # noqa: E402
import temu_publish_presets as ps  # noqa: E402

SCHEMA_FILE = ROOT / "data" / "temu-publish" / "schema_BHY.json"
SET_CAT = 31886   # 男士休闲套装（套装有「长裤套装/2件套」这类选项）


class TestPresets(unittest.TestCase):
    def test_names(self):
        self.assertIn("套装", ps.names())

    def test_set_preset_matches_screenshot(self):
        a = ps.resolve("套装")
        self.assertEqual(a["套装组成件数"], "2件套")
        self.assertEqual(a["成分"], {"聚酯纤维(涤纶)Polyester": 95, "氨纶Elastane": 5})
        self.assertEqual(a["面料纹理1克重（g/m²)"], "180")
        self.assertEqual(a["面料纹理1成分"],
                         {"聚酯纤维(涤纶)Polyester": 95, "氨纶Elastane": 5})
        self.assertEqual(a["面料"], "微弹")
        self.assertEqual(a["风格"], "学院")
        self.assertEqual(a["细节"], "口袋")
        self.assertEqual(a["适用人群"], "成人")
        self.assertEqual(a["领型"], "圆领")

    def test_override_wins_and_does_not_mutate_preset(self):
        before = copy.deepcopy(ps.SET_ATTRS)
        a = ps.resolve("套装", {"季节": "四季", "细节": "无"})
        self.assertEqual(a["季节"], "四季")
        self.assertEqual(a["细节"], "无")
        self.assertEqual(ps.SET_ATTRS, before, "预设本体不能被污染")

    def test_unknown_preset_is_empty(self):
        self.assertEqual(ps.resolve("不存在"), {})

    def test_alias_set_and_top(self):
        self.assertEqual(ps.resolve("set")["套装组成件数"], "2件套")
        self.assertEqual(ps.resolve("top")["材质"], "针织面料")


class TestPresetInBuild(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not SCHEMA_FILE.is_file():
            raise unittest.SkipTest("缺少 schema_BHY.json")
        cls.schema = json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))
        if not (cls.schema.get("templates") or {}).get(str(SET_CAT)):
            raise unittest.SkipTest("schema 里没有套装类目 %s" % SET_CAT)

    def _spec(self):
        return {
            "cat_id": SET_CAT,
            "title": "测试套装", "title_en": "test set",
            "sites": ["美国站"], "warehouses": ["恒信加州3"],
            "freight_template_id": "HFT-17641354508533933163",
            "attributes_preset": "套装",
            "attributes": {},
            "ext_code": "T-1", "color": "混合色",
            "images": ["https://x/a.jpg"],
            "sizes": {"S": {"ext_code": "T-1-S", "price_usd": 39.99, "weight_g": 600}},
        }

    def test_preset_fills_piece_count(self):
        payload, errs, warns = pb.build_draft_save_payload(
            self._spec(), self.schema, pic_resolver=lambda u: u)
        props = {p["propName"]: p for p in payload["productPropertyReqs"]}
        self.assertIn("套装组成件数", props)
        self.assertEqual(props["套装组成件数"]["propValue"], "2件套")

    def test_spec_attributes_override_preset(self):
        sp = self._spec()
        sp["attributes"] = {"套装组成件数": "3件套", "风格": "运动"}
        payload, errs, _ = pb.build_draft_save_payload(
            sp, self.schema, pic_resolver=lambda u: u)
        props = {p["propName"]: p for p in payload["productPropertyReqs"]}
        vals = [p["propValue"] for p in payload["productPropertyReqs"]
                if p["propName"] == "套装组成件数"]
        self.assertIn("3件套", vals)
        self.assertNotIn("2件套", vals)
        self.assertEqual(props["风格"]["propValue"], "运动")

    def test_bad_preset_name_is_warn_not_crash(self):
        sp = self._spec()
        sp["attributes_preset"] = "不存在的预设"
        _, _, warns = pb.build_draft_save_payload(sp, self.schema,
                                                  pic_resolver=lambda u: u)
        self.assertTrue(any("attributes_preset" in w for w in warns))


if __name__ == "__main__":
    unittest.main()
