# -*- coding: utf-8 -*-
"""BHY 207202-5SetC 女士宽松短袖 T 恤 5 件套 spec（新 pipeline 口径）。

  BHY-207202-5SetC  $25.99
类目 33980 女士户外 T 恤，私有尺码表 207202（17596008125277）：
  S/M/L/XL/XXL：胸围全围 108/114/120/126/134、衣长 72/73/74/75/77、袖长 22/22.5/23/23.5/24
重量 S/M/L/XL/XXL = 600/640/680/720/760 g（用户 2026-12-29）
颜色 混合色（5 件套 5 色混装）；material_image 独立 1:1。
属性参考 BHY 历史 207202（聚酯 100%、无弹、圆领、无印花、140g 等）。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

OUT = Path(r"D:\AI-workplace\TEMU\out\207202-5setc")

CAT_ID = 33980
SIZE_TPL = 17596008125277
PRICE = 25.99
COLOR = "混合色"
WEIGHTS = {"S": 600, "M": 640, "L": 680, "XL": 720, "XXL": 760}

SIZE_VALUES = {
    "S":   {"胸围": 108, "衣长": 72, "袖长": 22},
    "M":   {"胸围": 114, "衣长": 73, "袖长": 22.5},
    "L":   {"胸围": 120, "衣长": 74, "袖长": 23},
    "XL":  {"胸围": 126, "衣长": 75, "袖长": 23.5},
    "XXL": {"胸围": 134, "衣长": 77, "袖长": 24},
}

ATTRS = {
    "材质": "聚酯纤维(涤纶）",
    "成分": {"聚酯纤维(涤纶)Polyester": 100},
    "风格": "休闲",
    "护理说明": "可机洗且不可干洗",
    "领型": "圆领",
    "面料": "无弹",
    "是否透明": "否",
    "图案": "纯色",
    "细节": "无",
    "季节": "春/夏/秋",
    "织造方式": "针织(含钩织、毛织面料)",
    "印花类型": "无印花",
    "面料纹理1": "光面",
    "面料纹理2": "光面",
    "里料纹理": "无里料/无内衬",
    "面料克重1（g/m²)": "140",
    "面料克重2（g/m²)": "140",
    "里料克重（g/m²)": "140",
    "基布成分": "聚酯纤维(涤纶）",
    "是否含PFAS物质": "否",
    "款式来源": "打版款",
    "门襟类型": "套头衫",
    "内里是否加绒": "否",
}

TITLE = ("5 Pcs Women's Oversized Short Sleeve T Shirts Casual Loose Crew "
         "Neck Workout Athletic Gym Basic Tees Summer Tops")


def main() -> int:
    imgs = sorted((OUT / "img").glob("*.jpg"))
    if not imgs:
        raise SystemExit("没有图片（先跑 _prep_207202_5setc.py）")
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
        "ext_code": "BHY-207202-5SetC",
        "color": COLOR,
        "images": [str(p).replace("\\", "/") for p in imgs],
        "default_volume_cm": [30, 25, 4],
        "sizes": {
            sz: {
                "ext_code": "BHY-207202-5SetC-%s" % sz,
                "price_usd": PRICE,
                "weight_g": w,
                "stock": 0,
            } for sz, w in WEIGHTS.items()
        },
    }
    p = OUT / "spec_BHY-207202-5SetC.json"
    p.write_text(json.dumps(sp, ensure_ascii=False, indent=2), encoding="utf-8")
    print("写出:", p)
    print("  图 %d 张 | 尺码表 %s | $%.2f" % (len(imgs), SIZE_TPL, PRICE))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
