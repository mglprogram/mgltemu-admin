# -*- coding: utf-8 -*-
"""多复色 SKC 固化测试。

★ 2026-12-05 行为变更（重要）：
  早期做法：多个复色用「混合色 / 混合色1 / 混合色2」自定义色（specId=0）。
  实测坑：自定义色 specId=0 会让后台**不生成 SKU 行**，提交报
  「Product SKU List cannot be empty」，且草稿里没地方填重量/价格/货号。
  202301 / 207310 / 102105 三次踩坑后固化：
    · 颜色必须是类目**标准色值**，不同 SKC 用不同标准色
    · 自定义色、重复色 → plan 阶段本地报错，不许静默放行

另外保留：extCode 唯一性校验、每个 SKC 各自图片。
"""
from __future__ import annotations

import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts" / "goods"))

import temu_publish_build as pb  # noqa: E402

SCHEMA_FILE = ROOT / "data" / "temu-publish" / "schema_BHY.json"
CAT = 31883
ATTRS = {
    "材质": "聚酯纤维(涤纶）", "成分": {"聚酯纤维(涤纶）": 100}, "风格": "运动",
    "护理说明": "可机洗且不可干洗", "类型": "运动衫&连帽衫", "领型": "连帽",
    "面料": "高弹", "是否透明": "否", "图案": "纯色", "细节": "无",
    "场景": ["休闲"], "适用人群": "男士", "季节": ["春"], "场合": "运动",
    "版型": "常规", "织造方式": "针织(含钩织、毛织面料)", "印花类型": "无印花",
    "面料纹理1": "光面", "里料纹理": "无里料/无内衬",
    "面料克重1（g/m²)": "140",
}


def _skc(tag: str, color: str | None = None) -> dict:
    out = {
        "ext_code": "BHY-T-%s" % tag,
        "images": ["https://x/%s.jpg" % tag],
        "sizes": {"S": {"ext_code": "BHY-T-%s-S" % tag, "price_usd": 49.99, "weight_g": 600}},
    }
    if color is not None:
        out["color"] = color
    return out


class TestMultiColorSkc(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not SCHEMA_FILE.is_file():
            raise unittest.SkipTest("缺少 schema_BHY.json")
        cls.schema = json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))
        if not (cls.schema.get("templates") or {}).get(str(CAT)):
            raise unittest.SkipTest("schema 里没有类目 %s" % CAT)

    def _build(self, skcs):
        spec = {
            "cat_id": CAT, "title": "测试", "title_en": "test",
            "sites": ["美国站"], "warehouses": ["恒信加州3"],
            "freight_template_id": "HFT-17641354508533933163",
            "size_template_id": 17595940022053,
            # 新 pipeline：materialImgUrl 必须显式独立 1:1 素材图
            "material_image": str(Path(__file__).with_name("_fixture_material_1x1.jpg")),
            "skcs": skcs, "attributes": copy.deepcopy(ATTRS),
        }
        return pb.build_draft_save_payload(spec, self.schema, pic_resolver=lambda u: u)

    # ---------- 标准色：放行 ----------

    def test_standard_colors_pass(self):
        """不同 SKC 用不同标准色 → 通过"""
        payload, errs, _ = self._build([_skc("A", "黑色"), _skc("B", "灰色")])
        self.assertEqual(errs, [], errs)
        self.assertEqual(len(payload["productSkcReqs"]), 2)

    def test_each_skc_keeps_own_images(self):
        a = _skc("A", "黑色")
        b = _skc("B", "灰色")
        b["images"] = ["https://x/b-only.jpg"]
        payload, errs, _ = self._build([a, b])
        self.assertEqual(errs, [], errs)
        self.assertEqual(payload["productSkcReqs"][1]["previewImgUrls"], ["https://x/b-only.jpg"])

    # ---------- 自定义色 / 重复色：本地拦截 ----------

    def test_custom_color_is_error(self):
        """自定义色（类目色表里没有）→ 必须报错，不能静默放行"""
        _, errs, _ = self._build([_skc("A", "混合色1"), _skc("B", "混合色2")])
        self.assertTrue(any("不是类目标准色值" in e and "Product SKU List" in e for e in errs), errs)

    def test_duplicate_color_is_error(self):
        """同色两个 SKC → 第二个会被静默吞掉，必须报错"""
        _, errs, _ = self._build([_skc("A", "黑色"), _skc("B", "黑色")])
        self.assertTrue(any("同一个颜色" in e for e in errs), errs)

    def test_missing_color_inherits_and_duplicates_error(self):
        """未写 color 的 SKC 继承基础色，若与前面相同 → 报错"""
        _, errs, _ = self._build([_skc("A", "黑色"), _skc("B"), _skc("C")])
        self.assertTrue(any("同一个颜色" in e for e in errs), errs)

    # ---------- extCode 唯一性 ----------

    def test_duplicate_skc_extcode_is_error(self):
        a = _skc("A", "黑色")
        b = _skc("A", "灰色")
        _, errs, _ = self._build([a, b])
        self.assertTrue(any("SKC extCode 重复" in e for e in errs), errs)

    def test_duplicate_sku_extcode_is_error(self):
        a = _skc("A", "黑色")
        b = _skc("B", "灰色")
        b["sizes"] = {"S": {"ext_code": "BHY-T-A-S", "price_usd": 49.99, "weight_g": 600}}
        _, errs, _ = self._build([a, b])
        self.assertTrue(any("SKU extCode 重复" in e for e in errs), errs)


if __name__ == "__main__":
    unittest.main()
