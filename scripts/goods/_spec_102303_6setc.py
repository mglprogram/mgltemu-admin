# -*- coding: utf-8 -*-
"""BEL 102303-6SetC 男士休闲运动背心 6 件套 spec（新 pipeline 口径）。

  BEL-102303-6SetC  $25.99
类目 31866 男士休闲运动背心，私有尺码表 102303（17596008066285）
  S/M/L/XL/XXL：胸围全围 100/108/116/126/134，衣长 71/72.5/74/76.5/78
重量 S/M/L/XL/XXL = 700/740/780/820/860 g（用户 2026-12-29）
颜色 混合色（6 件套 6 色混装）；material_image 独立 1:1。
属性参考 BEL 历史 102303 商品口径（聚酯纤维 100%、无弹、常规、背心上衣、圆领、140g 等）。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

OUT = Path(r"D:\AI-workplace\TEMU\out\102303-6setc")

CAT_ID = 31866
SIZE_TPL = 17596008066285
PRICE = 25.99
COLOR = "混合色"
WEIGHTS = {"S": 700, "M": 740, "L": 780, "XL": 820, "XXL": 860}

SIZE_VALUES = {
    "S":   {"衣长": 71,   "胸围": 100},
    "M":   {"衣长": 72.5, "胸围": 108},
    "L":   {"衣长": 74,   "胸围": 116},
    "XL":  {"衣长": 76.5, "胸围": 126},
    "XXL": {"衣长": 78,   "胸围": 134},
}

ATTRS = {
    "材质": "聚酯纤维(涤纶）",
    "成分": {"聚酯纤维(涤纶）": 100},
    "风格": "运动",
    "护理说明": "可机洗且不可干洗",
    "类型": "背心上衣",
    "领型": "圆领",
    "面料": "无弹",
    "是否透明": "否",
    "图案": "纯色",
    "细节": "无",
    "场景": ["休闲", "跑步", "瑜伽", "训练", "徒步&户外"],
    "适用人群": "男士",
    "季节": "夏",
    "场合": ["运动", "休闲外出"],
    "版型": "常规",
    "织造方式": "针织(含钩织、毛织面料)",
    "面料纹理1": "光面",
    "面料纹理2": "光面",
    "面料克重1（g/m²)": "140",
    "面料克重2（g/m²)": "140",
    "里料纹理": "光面",
    "里料克重（g/m²)": "140",
    "里衬成分": "聚酯纤维(涤纶）",
    "款式来源": "打版款",
    "门襟类型": "套头衫",
    "内里是否加绒": "否",
}

TITLE = ("6 Pack Men's Quick Dry Workout Tank Tops Breathable Gym Sleeveless "
         "Muscle Shirts Casual Athletic Summer Vests")


def main() -> int:
    imgs = sorted((OUT / "img").glob("*.jpg"))
    if not imgs:
        raise SystemExit("没有图片（先跑 _prep_102303_6setc.py）")
    sp = {
        "cat_id": CAT_ID,
        "sites": ["美国站"],
        "warehouses": ["恒信加州3仓", "加州3仓"],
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
        "ext_code": "BEL-102303-6SetC",
        "color": COLOR,
        "images": [str(p).replace("\\", "/") for p in imgs],
        "default_volume_cm": [30, 25, 4],
        "sizes": {
            sz: {
                "ext_code": "BEL-102303-6SetC-%s" % sz,
                "price_usd": PRICE,
                "weight_g": w,
                "stock": 0,
            } for sz, w in WEIGHTS.items()
        },
    }
    p = OUT / "spec_BEL-102303-6SetC.json"
    p.write_text(json.dumps(sp, ensure_ascii=False, indent=2), encoding="utf-8")
    print("写出:", p)
    print("  图 %d 张 | 尺码表 %s | $%.2f" % (len(imgs), SIZE_TPL, PRICE))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
