# -*- coding: utf-8 -*-
"""多复色提交（product/add）的顶层图片规则单测。

2026-11-30 实测（207310 两件套 6 复色）：
  · `materialImgUrl` 空 → `1000002 Material Image cannot be empty`
  · 顶层 carouselImageUrls 不含各 SKC 首图 → `2000016 服饰类目货品轮播图不合法`
  · 顶层 = 各 SKC 的 colorImageUrl 依次排列 → 通过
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
CAT = 31932   # 女士运动上装和下装套装

ATTRS = {
    "材质": "聚酯纤维(涤纶）",
    "成分": {"聚酯纤维(涤纶)Polyester": 95, "氨纶Elastane": 5},
    "基布成分": "聚酯纤维(涤纶)Polyester",
    "风格": "优雅专项",
    "护理说明": "可机洗且不可干洗",
    "领型": "圆领",
    "面料": "微弹",
    "是否透明": "否",
    "图案": "纯色",
    "季节": "春/夏/秋",
    "细节": "口袋",
    "印花类型": "无印花",
    "织造方式": "针织(含钩织、毛织面料)",
    "类型": "套装",
    "套装组成件数": "2件套",
    "面料纹理1": "光面",
    "面料纹理2": "光面",
    "面料纹理1克重（g/m²)": "180",
    "面料纹理2克重（g/m²)": "180",
    "面料纹理1成分": {"聚酯纤维(涤纶)Polyester": 95, "氨纶Elastane": 5},
    "面料纹理2成分": {"聚酯纤维(涤纶)Polyester": 95, "氨纶Elastane": 5},
    "里料纹理1": "无里料/无内衬",
    "里料纹理2": "无里料/无内衬",
}

COLORS = ["灰色", "咖啡色", "黑色", "深棕色", "浅灰色", "深灰色"]


def _spec(n_color: int) -> dict:
    skcs = []
    for i, color in enumerate(COLORS[:n_color]):
        skcs.append({
            "ext_code": "BHY-T-%d" % i,
            "color": color,
            "images": ["https://x/c%d-%d.jpg" % (i, j) for j in range(3)],
            "sizes": {"S": {"ext_code": "BHY-T-%d-S" % i, "price_usd": 30.99,
                            "weight_g": 360}},
        })
    return {
        "cat_id": CAT, "title": "测试套装", "title_en": "test set",
        "sites": ["美国站"], "warehouses": ["恒信加州3"],
        "freight_template_id": "HFT-17641354508533933163",
        "size_template_id": 17595945918203,
        # 新 pipeline：materialImgUrl 必须显式独立 1:1 素材图
        "material_image": str(Path(__file__).with_name("_fixture_material_1x1.jpg")),
        "skcs": skcs,
        "attributes": copy.deepcopy(ATTRS),
    }


class TestMultiColorCarousel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not SCHEMA_FILE.is_file():
            raise unittest.SkipTest("缺少 schema_BHY.json")
        cls.schema = json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))
        if not (cls.schema.get("templates") or {}).get(str(CAT)):
            raise unittest.SkipTest("schema 里没有类目 %s" % CAT)

    def _build(self, n_color: int):
        return pb.build_draft_save_payload(_spec(n_color), self.schema,
                                           pic_resolver=lambda u: u)

    def test_material_image_never_empty(self):
        payload, errs, _ = self._build(2)
        self.assertEqual(errs, [])
        self.assertTrue(payload["materialImgUrl"], "materialImgUrl 不能为空")

    def test_carousel_contains_every_color_lead(self):
        for n in (2, 3, 6):
            payload, errs, _ = self._build(n)
            self.assertEqual(errs, [])
            top = payload["carouselImageUrls"]
            for k in payload["productSkcReqs"]:
                lead = k.get("colorImageUrl") or k["previewImgUrls"][0]
                self.assertIn(lead, top,
                              "%d 色时 SKC %s 的首图不在顶层轮播图里"
                              % (n, k["extCode"]))

    def test_carousel_is_one_per_color(self):
        payload, errs, _ = self._build(6)
        self.assertEqual(errs, [])
        self.assertEqual(len(payload["carouselImageUrls"]), 6)

    def test_single_color_keeps_its_own_images(self):
        payload, errs, _ = self._build(1)
        self.assertEqual(errs, [])
        skc = payload["productSkcReqs"][0]
        self.assertEqual(payload["carouselImageUrls"], skc["previewImgUrls"])

    def test_explicit_carousel_images_win(self):
        sp = _spec(3)
        sp["carousel_images"] = ["https://x/manual-1.jpg", "https://x/manual-2.jpg"]
        payload, errs, _ = pb.build_draft_save_payload(
            sp, self.schema, pic_resolver=lambda u: u)
        self.assertEqual(errs, [])
        self.assertEqual(payload["carouselImageUrls"],
                         ["https://x/manual-1.jpg", "https://x/manual-2.jpg"])


if __name__ == "__main__":
    unittest.main()
