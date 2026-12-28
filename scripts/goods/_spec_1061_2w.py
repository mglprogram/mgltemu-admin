# -*- coding: utf-8 -*-
"""BHY 1061-2W 男士白色 2 件装长袖速干户外上衣 spec（新 pipeline 口径）。

  BHY-1061-2W  $19.99
类目 33958 男士运动上衣，私有尺码表 1061-2W (17596005187340)。
  胸围全围 98/104/112/120/128、衣长 71/73/75/77/80、袖长 63/64/65/66/67（全围不 ×2）
重量 S/M/L/XL/XXL = 280/300/320/340/360 g
颜色：白色（类目标准色，单一 SKC）；material_image 独立 1:1 1000x1000。
标题中性表述，避免 UPF/SPF/防晒功效宣称。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

OUT = Path(r"D:\AI-workplace\TEMU\out\1061-2W-bhy")

CAT_ID = 33958
SIZE_TPL = 17596005187340
PRICE = 19.99
COLOR = "白色"
WEIGHTS = {"S": 280, "M": 300, "L": 320, "XL": 340, "XXL": 360}

SIZE_VALUES = {
    "S":   {"衣长": 71, "胸围": 98,  "袖长": 63},
    "M":   {"衣长": 73, "胸围": 104, "袖长": 64},
    "L":   {"衣长": 75, "胸围": 112, "袖长": 65},
    "XL":  {"衣长": 77, "胸围": 120, "袖长": 66},
    "XXL": {"衣长": 80, "胸围": 128, "袖长": 67},
}

# 按类目 33958 属性模板实际可选值填写，成分比例之和 = 100%
ATTRS = {
    "材质": "聚酯纤维(涤纶）",
    "成分": {"聚酯纤维(涤纶）": 90, "氨纶（Elastane）": 10},
    "里衬成分": "聚酯纤维(涤纶）",
    "风格": "运动",
    "护理说明": "可机洗且不可干洗",
    "类型": "上衣",
    "领型": "圆领",
    "面料": "微弹",
    "是否透明": "否",
    "图案": "纯色",
    "细节": "无",
    "袖长": "长袖",
    "场景": ["徒步&户外", "跑步"],
    "适用人群": "男士",
    "季节": "夏",
    "场合": "运动",
    "版型": "常规",
    "织造方式": "针织(含钩织、毛织面料)",
    "面料纹理1": "光面",
    "里料纹理": "无里料/无内衬",
    "面料克重1（g/m²)": "160",
    "面料克重2（g/m²)": "160",
    "里料克重（g/m²)": "0",
}

TITLE = ("2 Pack Men's Long Sleeve Quick Dry Breathable Outdoor Performance "
         "T Shirts Lightweight Crew Neck Active Casual Workout Tops")


def main() -> int:
    imgs = sorted((OUT / "img").glob("*.jpg"))
    if not imgs:
        raise SystemExit("没有图片（先跑 _prep_1061_2W.py）")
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
        "ext_code": "BHY-1061-2W",
        "color": COLOR,
        "images": [str(p).replace("\\", "/") for p in imgs],
        "default_volume_cm": [30, 25, 4],
        "sizes": {
            sz: {
                "ext_code": "BHY-1061-2W-%s" % sz,
                "price_usd": PRICE,
                "weight_g": w,
                "stock": 0,
            } for sz, w in WEIGHTS.items()
        },
    }
    p = OUT / "spec_1061-2W.json"
    p.write_text(json.dumps(sp, ensure_ascii=False, indent=2), encoding="utf-8")
    print("写出:", p)
    print("  图 %d 张 | 尺码表 %s | $%.2f | %s" % (len(imgs), SIZE_TPL, PRICE, COLOR))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
