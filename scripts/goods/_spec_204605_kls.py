# -*- coding: utf-8 -*-
"""KLS 204605 女士抽绳阔腿运动长裤 3 件套 spec。

  BK-204605-3BHP  $35.99（用户 2026-12-17）

类目 34610 女士运动长裤（KLS 店铺，端口 53027）。
尺码：私有模板 204605（17595983069287，修正了公共模板 XXL 腰围 42→82）
      裤长 99/100/101/102/103、裤内长 72、
      腰围全围 66/70/74/78/82（半围×2）、臀围全围 92/96/100/104/108（半围×2）
重量：S/M/L/XL/XXL = 540/570/600/630/660 g（用户 2026-12-17）
颜色：混合色（3BHP 三色混装黑/灰/粉，用户确认）
标题：用户给的原文，无防晒/礼物等违规词，可原样使用。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

OUT = Path(r"D:\AI-workplace\TEMU\out\204605-kls")

CAT_ID = 34610
SIZE_TPL = 17595983069287
COLOR = "混合色"
PRICE = 35.99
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
    "领型": None,   # 裤子无领型属性，删除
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
    "季节": ["春", "夏", "秋"],
}

TITLE = ("3PCS Women Comfy Lounge Sweatpants Elastic Drawstring Waist Loose "
         "Straight Wide Leg Athletic Joggers with Side Pockets Daily Casual "
         "Workout Trousers")


def main() -> int:
    imgs = sorted((OUT / "img").glob("*.jpg"))
    if not imgs:
        raise SystemExit("没有图片（先跑 _prep_204605_kls.py）")
    attrs = {k: v for k, v in ATTRS.items() if v is not None}
    sp = {
        "cat_id": CAT_ID,
        "sites": ["美国站"],
        "warehouses": ["恒信加州3", "加州3仓"],
        "title": TITLE,
        "title_en": TITLE,
        "freight_template_id": "HFT-17641354508533933163",
        "shipment_limit_hours": 48,
        "origin": {"countryShortName": "CN", "region2Id": 43000000000006},
        "attributes": attrs,
        "size_profile": "pants",
        "size_template_id": SIZE_TPL,
        "size_values": SIZE_VALUES,
        "ext_code": "BK-204605-3BHP",
        "color": COLOR,
        "images": [str(p).replace("\\", "/") for p in imgs],
        "default_volume_cm": [30, 25, 5],
        "sizes": {
            sz: {
                "ext_code": "BK-204605-3BHP-%s" % sz,
                "price_usd": PRICE,
                "weight_g": w,
                "stock": 0,
            } for sz, w in WEIGHTS.items()
        },
    }
    p = OUT / "spec_204605-kls.json"
    p.write_text(json.dumps(sp, ensure_ascii=False, indent=2), encoding="utf-8")
    print("写出:", p)
    print("  图 %d 张 | 尺码表 %s | $%.2f" % (len(imgs), SIZE_TPL, PRICE))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
