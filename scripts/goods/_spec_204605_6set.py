# -*- coding: utf-8 -*-
"""KLS 204605 女士抽绳阔腿裤 6 件套 spec（新 pipeline 口径）。

  BK-204605-6SetA  $35.99
类目 34610 女士运动长裤，私有尺码表 204605（17596002553949）。
  裤长 99/100/101/102/103、裤内长 72、
  腰围全围 66/70/74/78/82（半围×2）、臀围 92/96/100/104/108（×2）
重量 S/M/L/XL/XXL = 540/570/600/630/660 g（用户 2026-12-26）
颜色：混合色（6件套黑/灰/粉混装）；material_image 独立 1:1。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

OUT = Path(r"D:\AI-workplace\TEMU\out\204605-kls6")

CAT_ID = 34610
SIZE_TPL = 17596002553949
PRICE = 35.99
COLOR = "混合色"
WEIGHTS = {"S": 540, "M": 570, "L": 600, "XL": 630, "XXL": 660}

SIZE_VALUES = {
    "S":   {"裤长": 99,  "腰围": 66, "臀围": 92},
    "M":   {"裤长": 100, "腰围": 70, "臀围": 96},
    "L":   {"裤长": 101, "腰围": 74, "臀围": 100},
    "XL":  {"裤长": 102, "腰围": 78, "臀围": 104},
    "XXL": {"裤长": 103, "腰围": 82, "臀围": 108},
}

ATTRS = {
    "材质": "聚酯纤维(涤纶）",
    "成分": {"聚酯纤维(涤纶)Polyester": 80, "棉Cotton": 20},
    "基布成分": "聚酯纤维(涤纶)Polyester",
    "里衬成分": "聚酯纤维(涤纶)Polyester",
    "风格": "休闲",
    "护理说明": "可机洗且不可干洗",
    "类型": "运动裤",
    "图案": "纯色",
    "是否透明": "否",
    "面料": "微弹",
    "细节": "口袋",
    "印花类型": "无印花",
    "织造方式": "针织(含钩织、毛织面料)",
    "面料纹理1": "光面",
    "里料纹理": "无里料/无内衬",
    "面料克重1（g/m²)": "180",
    "面料克重2（g/m²)": "180",
    "里料克重（g/m²)": "180",
    "适用人群": "成人",
    "季节": "春",
}

TITLE = ("6 Pcs Women Comfy Lounge Sweatpants Elastic Drawstring Waist Loose "
         "Straight Wide Leg Athletic Joggers with Side Pockets Daily Casual "
         "Workout Trousers")


def main() -> int:
    imgs = sorted((OUT / "img").glob("*.jpg"))
    if not imgs:
        raise SystemExit("没有图片（先跑 _prep_204605_6set.py）")
    sp = {
        "cat_id": CAT_ID,
        "sites": ["美国站"],
        "warehouses": ["恒信加州3", "加州3仓"],
        "title": TITLE,
        "title_en": TITLE,
        "material_image": str(OUT / "material_1x1.jpg").replace("\\", "/"),
        "freight_template_id": "HFT-17641354508533933163",
        "shipment_limit_hours": 48,
        "origin": {"countryShortName": "CN", "region2Id": 43000000000006},
        "attributes": ATTRS,
        "size_profile": "pants",
        "size_template_id": SIZE_TPL,
        "size_values": SIZE_VALUES,
        "ext_code": "BK-204605-6SetA",
        "color": COLOR,
        "images": [str(p).replace("\\", "/") for p in imgs],
        "default_volume_cm": [30, 25, 5],
        "sizes": {
            sz: {
                "ext_code": "BK-204605-6SetA-%s" % sz,
                "price_usd": PRICE,
                "weight_g": w,
                "stock": 0,
            } for sz, w in WEIGHTS.items()
        },
    }
    p = OUT / "spec_204605-6set.json"
    p.write_text(json.dumps(sp, ensure_ascii=False, indent=2), encoding="utf-8")
    print("写出:", p)
    print("  图 %d 张 | 尺码表 %s | $%.2f" % (len(imgs), SIZE_TPL, PRICE))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
