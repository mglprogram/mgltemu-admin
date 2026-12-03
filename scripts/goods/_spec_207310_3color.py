# -*- coding: utf-8 -*-
"""生成 207310 三复色（2HC/2BC/2BH）单 SPU spec。

属性沿用 2026-11-30 已提交成功的 207310（productId 44608808594）那套，
只改：颜色、货号、图片顺序（按编辑页图位：售卖品体现→材质→版型→细节→工艺）。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

OUT = Path(r"D:\AI-workplace\TEMU\out\207310-3color")

#: 复色 → (标准色名, 说明)
COLORS = {
    "2HC": "灰色",
    "2BC": "咖啡色",
    "2BH": "深灰色",
}

SIZES = {
    "S": 360, "M": 400, "L": 450, "XL": 500, "XXL": 560,
}

SIZE_VALUES = {
    "S":   {"衣长": 51,   "胸围": 82,  "袖长": 60},
    "M":   {"衣长": 52,   "胸围": 86,  "袖长": 61},
    "L":   {"衣长": 53.5, "胸围": 92,  "袖长": 62},
    "XL":  {"衣长": 55,   "胸围": 98,  "袖长": 63},
    "XXL": {"衣长": 56.5, "胸围": 104, "袖长": 64},
}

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
    "套装类型": "裤子",
    "下装类型": "裤子",
    "面料纹理1": "光面",
    "面料纹理2": "光面",
    "面料纹理1克重（g/m²)": "180",
    "面料纹理2克重（g/m²)": "180",
    "面料纹理1成分": {"聚酯纤维(涤纶)Polyester": 95, "氨纶Elastane": 5},
    "面料纹理2成分": {"聚酯纤维(涤纶)Polyester": 95, "氨纶Elastane": 5},
    "里料纹理1": "无里料/无内衬",
    "里料纹理2": "无里料/无内衬",
}

TITLE_EN = ("2 Pcs Womens Two Piece Lounge Sets Long Sleeve Top Wide Leg Pants "
            "Casual Solid Outfits With Pockets")


def build() -> dict:
    skcs = []
    for code, color in COLORS.items():
        img_dir = OUT / code / "img"
        imgs = sorted(p for p in img_dir.glob("*.jpg"))
        if not imgs:
            raise SystemExit("没有图片: %s" % img_dir)
        skcs.append({
            "ext_code": "BHY-207310-%s" % code,
            "color": color,
            "images": [str(p).replace("\\", "/") for p in imgs],
        })
    return {
        "cat_id": 31932,
        "sites": ["美国站"],
        "warehouses": ["恒信加州3", "加州三仓"],
        "title": TITLE_EN,
        "title_en": TITLE_EN,
        "freight_template_id": "HFT-17641354508533933163",
        "shipment_limit_hours": 48,
        "origin": {"countryShortName": "CN", "region2Id": 43000000000006},
        "attributes_preset": "套装",
        "attributes": ATTRS,
        # 套装类目 31932 的 classId=16 不允许 createSizeSpec（报「尺码参数暂不支持」），
        # 必须复用「上衣表(classId=5) + 下装表(classId=6)」双表 —— 与已提交的
        # 207310（productId 44608808594）用的是同一对，数值已核对与工厂表一致。
        "size_template_ids": [17595945918203, 17595945920004],
        "skcs": skcs,
        "default_volume_cm": [30, 25, 4],
        "sizes": {
            sz: {
                "ext_code": "",          # 由 pipeline 按 SKC 逐色生成
                "price_usd": 30.99,
                "weight_g": w,
                "stock": 0,
            } for sz, w in SIZES.items()
        },
    }


def main() -> int:
    sp = build()
    # 多 SKC 时外层 sizes 不参与，改成每个 SKC 各带一套
    base_sizes = sp.pop("sizes")
    for skc in sp["skcs"]:
        code = skc["ext_code"].split("BHY-207310-")[-1]
        skc["sizes"] = {
            sz: {
                "ext_code": "BHY-207310-%s-%s" % (code, sz),
                "price_usd": 30.99,
                "weight_g": w,
                "stock": 0,
            } for sz, w in SIZES.items()
        }
    p = OUT / "spec_207310-3color.json"
    p.write_text(json.dumps(sp, ensure_ascii=False, indent=2), encoding="utf-8")
    print("写出:", p)
    for skc in sp["skcs"]:
        print("  %-22s %-6s 图 %d 张" % (skc["ext_code"], skc["color"], len(skc["images"])))
        for u in skc["images"]:
            print("      ", Path(u).name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
