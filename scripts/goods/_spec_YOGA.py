# -*- coding: utf-8 -*-
"""BHY YOGA 女士运动裙裤 2 个链接 spec（新 pipeline 口径）。

  4SetB 单色  BHY-YOGA-4SetB  $30.99  混合色
  8Set 三复色  BHY-YOGA-8SetA  浅紫色
              BHY-YOGA-8SetB  黑色
              BHY-YOGA-8SetC  咖啡色
              $30.99

类目 29051 女士运动裙裤，私有尺码表 YOGA（17595996276386）：
  腰围全围 62/66/70/76/82、裙长 25、裤长 86/87.5/89/90.5/92
重量 S/M/L/XL/XXL = 720/760/800/840/880 g（用户 2026-12-23）
货号 6SetB/6SetC 按用户确认修正为 8SetB/8SetC（图库目录为 8Set）。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

OUT = Path(r"D:\AI-workplace\TEMU\out\YOGA")

CAT_ID = 29051
SIZE_TPL = 17595996276386
PRICE = 30.99
WEIGHTS = {"S": 720, "M": 760, "L": 800, "XL": 840, "XXL": 880}

SIZE_VALUES = {
    "S":   {"腰围": 62, "裙长": 25, "裤长": 86},
    "M":   {"腰围": 66, "裙长": 25, "裤长": 87.5},
    "L":   {"腰围": 70, "裙长": 25, "裤长": 89},
    "XL":  {"腰围": 76, "裙长": 25, "裤长": 90.5},
    "XXL": {"腰围": 82, "裙长": 25, "裤长": 92},
}

ATTRS = {
    "材质": "聚酯纤维(涤纶）",
    "成分": {"聚酯纤维(涤纶)Polyester": 85, "氨纶Elastane": 15},
    "基布成分": "聚酯纤维(涤纶)Polyester",
    "里衬成分": "聚酯纤维(涤纶)Polyester",
    "风格": "运动",
    "护理说明": "可机洗且不可干洗",
    "图案": "纯色",
    "是否透明": "否",
    "面料": "高弹",
    "细节": "无",
    "印花类型": "无印花",
    "织造方式": "针织(含钩织、毛织面料)",
    "版型": "修身",
    "适用人群": "成人",
    "季节": "夏",
    "类型": "直筒",
    "面料纹理1": "光面",
    "里料纹理": "无里料/无内衬",
    "面料克重1（g/m²)": "180",
    "面料克重2（g/m²)": "180",
    "里料克重（g/m²)": "180",
}

TITLE_FMT = ("%d Pcs Women's Skirted Leggings with Side Skirt High Waisted "
             "Stretchy Workout Yoga Pants Casual Activewear")

LINKS = {
    "4SetB": (4, [("4SetB", "混合色")]),
    "8Set":  (8, [("8SetA", "浅紫色"), ("8SetB", "黑色"), ("8SetC", "咖啡色")]),
}


def imgs_for(code: str):
    ps = sorted((OUT / code / "img").glob("*.jpg"))
    if not ps:
        raise SystemExit("没有图片: %s" % (OUT / code / "img"))
    return [str(p).replace("\\", "/") for p in ps]


def main() -> int:
    for tag, (pcs, variants) in LINKS.items():
        skcs = []
        for code, color in variants:
            skcs.append({
                "ext_code": "BHY-YOGA-%s" % code,
                "color": color,
                "images": imgs_for(code),
                "sizes": {
                    sz: {
                        "ext_code": "BHY-YOGA-%s-%s" % (code, sz),
                        "price_usd": PRICE,
                        "weight_g": w,
                        "stock": 0,
                    } for sz, w in WEIGHTS.items()
                },
            })
        sp = {
            "cat_id": CAT_ID,
            "sites": ["美国站"],
            "warehouses": ["恒信加州3", "加州三仓"],
            "title": TITLE_FMT % pcs,
            "title_en": TITLE_FMT % pcs,
            "material_image": str(OUT / (variants[0][0] + "_material.jpg")).replace("\\", "/"),
            "freight_template_id": "HFT-17641354508533933163",
            "shipment_limit_hours": 48,
            "origin": {"countryShortName": "CN", "region2Id": 43000000000006},
            "attributes": ATTRS,
            "size_profile": "pants",
            "size_template_id": SIZE_TPL,
            "size_values": SIZE_VALUES,
            "skcs": skcs,
            "default_volume_cm": [30, 25, 5],
        }
        p = OUT / ("spec_YOGA-%s.json" % tag)
        p.write_text(json.dumps(sp, ensure_ascii=False, indent=2), encoding="utf-8")
        print("%-6s $%.2f %d SKC" % (tag, PRICE, len(skcs)))
        for s in skcs:
            print("   %-20s %-6s 图%d" % (s["ext_code"], s["color"], len(s["images"])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
