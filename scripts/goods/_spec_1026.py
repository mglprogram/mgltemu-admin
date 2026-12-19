# -*- coding: utf-8 -*-
"""BHY 1026 男士紧身短袖 10 件套 spec（新 pipeline 口径）。

  BHY-1026-10SetA  $45.99
类目 30422 男士休闲运动T恤，私有尺码表 1026（17595988133988）。
重量 S/M/L/XL/XXL = 600/650/700/750/800 g（用户 2026-12-19）
颜色：混合色（10 件套混色）；material_image：独立 1:1（1000x1000）
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

OUT = Path(r"D:\AI-workplace\TEMU\out\1026")

CAT_ID = 30422
SIZE_TPL = 17595988133988
PRICE = 45.99
COLOR = "混合色"
WEIGHTS = {"S": 600, "M": 650, "L": 700, "XL": 750, "XXL": 800}

SIZE_VALUES = {
    "S":   {"衣长": 67, "胸围": 89,  "袖长": 29},
    "M":   {"衣长": 69, "胸围": 93,  "袖长": 30},
    "L":   {"衣长": 71, "胸围": 97,  "袖长": 31},
    "XL":  {"衣长": 73, "胸围": 101, "袖长": 32},
    "XXL": {"衣长": 75, "胸围": 105, "袖长": 33},
}

ATTRS = {
    "材质": "聚酯纤维(涤纶）",
    "成分": {"聚酯纤维(涤纶）": 90, "氨纶Elastane": 10},
    "里衬成分": "聚酯纤维(涤纶)Polyester",
    "风格": "运动",
    "护理说明": "可机洗且不可干洗",
    "类型": "紧身",
    "领型": "圆领",
    "图案": "纯色",
    "是否透明": "否",
    "面料": "高弹",
    "细节": "无",
    "印花类型": "无印花",
    "织造方式": "针织(含钩织、毛织面料)",
    "版型": "紧身",
    "袖长": "短袖",
    "适用人群": "男士",
    "季节": "春天",
    "面料纹理1": "光面",
    "里料纹理": "无里料/无内衬",
    "面料克重1（g/m²)": "180",
    "面料克重2（g/m²)": "180",
    "里料克重（g/m²)": "180",
}

TITLE = ("10 Pcs Men's Compression Short Sleeve Shirts Quick Dry Moisture "
         "Wicking Base Layer Tops Crew Neck Workout Athletic T-Shirts")


def main() -> int:
    imgs = sorted((OUT / "img").glob("*.jpg"))
    if not imgs:
        raise SystemExit("没有图片（先跑 _prep_1026.py）")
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
        "ext_code": "BHY-1026-10SetA",
        "color": COLOR,
        "images": [str(p).replace("\\", "/") for p in imgs],
        "default_volume_cm": [30, 25, 4],
        "sizes": {
            sz: {
                "ext_code": "BHY-1026-10SetA-%s" % sz,
                "price_usd": PRICE,
                "weight_g": w,
                "stock": 0,
            } for sz, w in WEIGHTS.items()
        },
    }
    p = OUT / "spec_1026.json"
    p.write_text(json.dumps(sp, ensure_ascii=False, indent=2), encoding="utf-8")
    print("写出:", p)
    print("  图 %d 张 | 尺码表 %s | $%.2f" % (len(imgs), SIZE_TPL, PRICE))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
