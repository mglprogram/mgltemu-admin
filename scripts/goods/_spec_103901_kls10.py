# -*- coding: utf-8 -*-
"""KLS 103901 保暖内衣 10 件套两复色 spec（新 pipeline 口径）。

  BK-103901-10SetA  黑色   $?（用户未给价，见下）
  BK-103901-10SetC  混合色

类目 30449 男士保暖内衣上衣，私有尺码表 103901（17595993492660）。
  衣长 66/69/72/75/78、胸围全围 92/98/104/110/116（腋下×2）、袖长 67/70/73/76/79
重量 S/M/L/XL/XXL = 800/850/900/950/1000 g（用户 2026-12-22）
面料 180g，85%涤纶+15%氨纶；标题自拟避免保暖功效词。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

OUT = Path(r"D:\AI-workplace\TEMU\out\103901-kls10")

CAT_ID = 30449
SIZE_TPL = 17595993492660
PRICE = 45.99   # 用户 2026-12-22 确认
WEIGHTS = {"S": 800, "M": 850, "L": 900, "XL": 950, "XXL": 1000}

SIZE_VALUES = {
    "S":   {"衣长": 66, "胸围": 92,  "袖长": 67},
    "M":   {"衣长": 69, "胸围": 98,  "袖长": 70},
    "L":   {"衣长": 72, "胸围": 104, "袖长": 73},
    "XL":  {"衣长": 75, "胸围": 110, "袖长": 76},
    "XXL": {"衣长": 78, "胸围": 116, "袖长": 79},
}

ATTRS = {
    "材质": "聚酯纤维(涤纶）",
    "成分": {"聚酯纤维(涤纶）": 85, "氨纶Elastane": 15},
    "里衬成分": "聚酯纤维(涤纶)Polyester",
    "护理说明": "可机洗且不可干洗",
    "领型": "圆领",
    "图案": "纯色",
    "是否透明": "否",
    "面料": "高弹",
    "细节": "无",
    "织造方式": "针织(含钩织、毛织面料)",
    "版型": "修身",
    "适用人群": "男士",
    "面料纹理1": "光面",
    "里料纹理": "绒面/PU",
    "面料克重1（g/m²)": "180",
    "面料克重2（g/m²)": "180",
    "里料克重（g/m²)": "180",
}

TITLE = ("10 Pcs Men's Long Sleeve Compression Base Layer Tops Crew Neck "
         "Lightweight Solid Undershirts Daily Wear")

SKCS = {
    "10SetA": "黑色",
    "10SetC": "混合色",
}


def main() -> int:
    skcs = []
    for code, color in SKCS.items():
        imgs = sorted((OUT / code / "img").glob("*.jpg"))
        if not imgs:
            raise SystemExit("没有图片: %s" % (OUT / code / "img"))
        skcs.append({
            "ext_code": "BK-103901-%s" % code,
            "color": color,
            "images": [str(p).replace("\\", "/") for p in imgs],
            "sizes": {
                sz: {
                    "ext_code": "BK-103901-%s-%s" % (code, sz),
                    "price_usd": PRICE,
                    "weight_g": w,
                    "stock": 0,
                } for sz, w in WEIGHTS.items()
            },
        })
    sp = {
        "cat_id": CAT_ID,
        "sites": ["美国站"],
        "warehouses": ["恒信加州3", "加州3仓"],
        "title": TITLE,
        "title_en": TITLE,
        "material_image": str(OUT / "10SetA_material.jpg").replace("\\", "/"),
        "freight_template_id": "HFT-17641354508533933163",
        "shipment_limit_hours": 48,
        "origin": {"countryShortName": "CN", "region2Id": 43000000000006},
        "attributes": ATTRS,
        "size_profile": "top",
        "size_template_id": SIZE_TPL,
        "size_values": SIZE_VALUES,
        "skcs": skcs,
        "default_volume_cm": [30, 25, 5],
    }
    p = OUT / "spec_103901-kls10.json"
    p.write_text(json.dumps(sp, ensure_ascii=False, indent=2), encoding="utf-8")
    print("写出:", p, "| $%.2f" % PRICE)
    for s in skcs:
        print("  %-22s %-6s 图 %d" % (s["ext_code"], s["color"], len(s["images"])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
