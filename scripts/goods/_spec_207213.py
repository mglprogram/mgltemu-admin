# -*- coding: utf-8 -*-
"""BHY 207213 女士宽松长袖上衣 4 件套 spec（新 pipeline 口径）。

  BHY-207213-4SetA  $29.99
类目 29076 女士长版上衣，私有尺码表 207213（17595991436321）。
  衣长 72/73/74/75/77、胸围全围 108/114/120/126/132、袖长 55/56/57/58/59
重量 S/M/L/XL/XXL = 560/600/640/680/720 g（用户 2026-12-21）
面料克重 180g（用户 2026-12-21）；颜色 混合色；material_image 独立 1:1。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

OUT = Path(r"D:\AI-workplace\TEMU\out\207213")

CAT_ID = 29076
SIZE_TPL = 17595991436321
PRICE = 29.99
COLOR = "混合色"
WEIGHTS = {"S": 560, "M": 600, "L": 640, "XL": 680, "XXL": 720}

SIZE_VALUES = {
    "S":   {"衣长": 72, "胸围": 108, "袖长": 55},
    "M":   {"衣长": 73, "胸围": 114, "袖长": 56},
    "L":   {"衣长": 74, "胸围": 120, "袖长": 57},
    "XL":  {"衣长": 75, "胸围": 126, "袖长": 58},
    "XXL": {"衣长": 77, "胸围": 132, "袖长": 59},
}

ATTRS = {
    "材质": "聚酯纤维(涤纶）",
    "成分": {"聚酯纤维(涤纶)Polyester": 100},
    "基布成分": "聚酯纤维(涤纶)Polyester",
    "里衬成分": "聚酯纤维(涤纶)Polyester",
    "风格": "休闲",
    "护理说明": "可机洗且不可干洗",
    "领型": "圆领",
    "图案": "纯色",
    "是否透明": "否",
    "面料弹性": "微弹",
    "细节": "无",
    "印花类型": "无印花",
    "织造方式": "针织(含钩织、毛织面料)",
    "版型": "宽松",
    "长度": "长款",
    "季节": "春",
    "款式来源": "打版款",
    "面料纹理1": "光面",
    "里料纹理": "无里料/无内衬",
    "面料克重1（g/m²)": "180",
    "面料克重2（g/m²)": "180",
    "里料克重（g/m²)": "180",
}

TITLE = ("4 Pcs Women's Oversized Long Sleeve T Shirts Casual Loose Fit "
         "Crew Neck Basic Tops Soft Breathable Daily Wear")


def main() -> int:
    imgs = sorted((OUT / "img").glob("*.jpg"))
    if not imgs:
        raise SystemExit("没有图片（先跑 _prep_207213.py）")
    sp = {
        "cat_id": CAT_ID,
        "sites": ["美国站"],
        "warehouses": ["恒信加州3", "加州三仓"],
        "title": TITLE,
        "title_en": TITLE,
        "material_image": str(OUT / "material_1x1.jpg").replace("\\", "/"),
        "freight_template_id": "HFT-17641354508533933163",
        "shipment_limit_hours": 48,
        "origin": {"countryShortName": "CN", "region2Id": 43000000000006},
        "attributes": ATTRS,
        "size_profile": "top",
        "size_template_id": SIZE_TPL,
        "size_values": SIZE_VALUES,
        "ext_code": "BHY-207213-4SetA",
        "color": COLOR,
        "images": [str(p).replace("\\", "/") for p in imgs],
        "default_volume_cm": [30, 25, 4],
        "sizes": {
            sz: {
                "ext_code": "BHY-207213-4SetA-%s" % sz,
                "price_usd": PRICE,
                "weight_g": w,
                "stock": 0,
            } for sz, w in WEIGHTS.items()
        },
    }
    p = OUT / "spec_207213.json"
    p.write_text(json.dumps(sp, ensure_ascii=False, indent=2), encoding="utf-8")
    print("写出:", p)
    print("  图 %d 张 | 尺码表 %s | $%.2f | 180g" % (len(imgs), SIZE_TPL, PRICE))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
