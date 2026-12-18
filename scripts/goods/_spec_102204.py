# -*- coding: utf-8 -*-
"""BHY 102204 男士速干短袖 3 个链接 spec。

  7SetA    $29.99  1 SKC（混合色）
  13SetA/B $40.99  2 SKC（卡其色 / 酒红色）
  14SetA   $45.99  1 SKC（混合色）

类目 34925 男士运动休闲 T 恤（BHY，端口 60924）。
尺码：私有模板 102204（17595986371967）
      衣长 71/72.5/74/76.5/78、胸围全围 100/108/116/126/134（腋下×2）、袖长 19.5/20.5/21.5/22.5/23.5
重量：S/M/L/XL/XXL = 720/780/820/860/900 g（用户 2026-12-18）
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

OUT = Path(r"D:\AI-workplace\TEMU\out\102204")

CAT_ID = 34925
SIZE_TPL = 17595986371967
WEIGHTS = {"S": 720, "M": 780, "L": 820, "XL": 860, "XXL": 900}

SIZE_VALUES = {
    "S":   {"衣长": 71,   "胸围": 100, "袖长": 19.5},
    "M":   {"衣长": 72.5, "胸围": 108, "袖长": 20.5},
    "L":   {"衣长": 74,   "胸围": 116, "袖长": 21.5},
    "XL":  {"衣长": 76.5, "胸围": 126, "袖长": 22.5},
    "XXL": {"衣长": 78,   "胸围": 134, "袖长": 23.5},
}

ATTRS = {
    "材质": "聚酯纤维(涤纶）",
    "成分": {"聚酯纤维(涤纶）": 100},   # 该类目成分值不带英文后缀
    "里衬成分": "聚酯纤维(涤纶)Polyester",
    "风格": "运动",
    "护理说明": "可机洗且不可干洗",
    "领型": "圆领",
    "图案": "纯色",
    "是否透明": "否",
    "面料": "微弹",
    "细节": "无",
    "印花类型": "无印花",
    "织造方式": "针织(含钩织、毛织面料)",
    "版型": "常规",
    "袖长": "短袖",
    "适用人群": "男士",
    "季节": ["春", "夏", "秋"],
    "场合": "运动",
    "面料纹理1": "光面",
    "里料纹理": "无里料/无内衬",
    "面料克重1（g/m²)": "160",
    "面料克重2（g/m²)": "160",
    "里料克重（g/m²)": "160",
}

TITLE_FMT = ("%d Pack Men's Quick Dry Short Sleeve T Shirts Crew Neck "
             "Lightweight Breathable Athletic Workout Tops")

#: 链接 → (件数, 价格, [(货号, 颜色)])
LINKS = {
    "7SetA":  (7, 29.99, [("7SetA", "混合色")]),
    "13Set":  (13, 40.99, [("13SetA", "卡其色"), ("13SetB", "酒红色")]),
    "14SetA": (14, 45.99, [("14SetA", "混合色")]),
}


def imgs_for(code: str):
    d = OUT / code / "img"
    ps = sorted(d.glob("*.jpg"))
    if not ps:
        raise SystemExit("没有图片: %s" % d)
    return [str(p).replace("\\", "/") for p in ps]


def main() -> int:
    for tag, (pcs, price, variants) in LINKS.items():
        skcs = []
        for code, color in variants:
            skcs.append({
                "ext_code": "BHY-102204-%s" % code,
                "color": color,
                "images": imgs_for(code),
                "sizes": {
                    sz: {
                        "ext_code": "BHY-102204-%s-%s" % (code, sz),
                        "price_usd": price,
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
            "freight_template_id": "HFT-17641354508533933163",
            "shipment_limit_hours": 48,
            "origin": {"countryShortName": "CN", "region2Id": 43000000000006},
            "attributes": ATTRS,
            "size_profile": "top",
            "size_template_id": SIZE_TPL,
            "size_values": SIZE_VALUES,
            "skcs": skcs,
            "default_volume_cm": [30, 25, 4],
        }
        p = OUT / ("spec_102204-%s.json" % tag)
        p.write_text(json.dumps(sp, ensure_ascii=False, indent=2), encoding="utf-8")
        print("%-7s $%.2f %d SKC" % (tag, price, len(skcs)))
        for s in skcs:
            print("   %-22s %-6s 图%d" % (s["ext_code"], s["color"], len(s["images"])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
