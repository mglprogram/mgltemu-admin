# -*- coding: utf-8 -*-
"""BHY 2039 孕妇瑜伽短裤 8 件套 spec（三复色一个 SPU）。

  BHY-2039-8SetA  藕色（主图豆粉）  $39.99
  BHY-2039-8SetB  藏青色           $39.99
  BHY-2039-8SetC  灰色             $39.99

类目 39133 孕妇短裤（BHY，端口 60924）。
尺码：私有模板 2039（17595986721168）
      腰围全围 66/70/74/78/82（上腰围×2）、臀围 84/88/92/96/100（×2）、裤内长 14/15/16/17/18
重量：S/M/L/XL/XXL = 540/580/620/660/700 g（用户 2026-12-18）
⚠ 色表无「豆粉色」，最接近的标准色是「藕色」，已按用户确认替换。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

OUT = Path(r"D:\AI-workplace\TEMU\out\2039")

CAT_ID = 39133
SIZE_TPL = 17595986721168
PRICE = 39.99
WEIGHTS = {"S": 540, "M": 580, "L": 620, "XL": 660, "XXL": 700}

SIZE_VALUES = {
    "S":   {"裤长": 14, "腰围": 66, "臀围": 84},
    "M":   {"裤长": 15, "腰围": 70, "臀围": 88},
    "L":   {"裤长": 16, "腰围": 74, "臀围": 92},
    "XL":  {"裤长": 17, "腰围": 78, "臀围": 96},
    "XXL": {"裤长": 18, "腰围": 82, "臀围": 100},
}

ATTRS = {
    "材质": "聚酯纤维(涤纶）",
    "成分": {"聚酯纤维(涤纶）": 80, "氨纶Elastane": 20},
    "里衬成分": "聚酯纤维(涤纶)Polyester",
    "风格": "运动",
    "护理说明": "可机洗且不可干洗",
    "图案": "纯色",
    "是否透明": "否",
    "面料": "高弹",
    "细节": "无",
    "织造方式": "针织(含钩织、毛织面料)",
    "版型": "修身",
    "适用人群": "孕产妇",
    "季节": "春天",   # 新 pipeline：季节单选；类目值用「春天」（无单独「春」）
    "面料纹理1": "光面",
    "里料纹理": "无里料/无内衬",
    "面料克重1（g/m²)": "180",
    "面料克重2（g/m²)": "180",
    "里料克重（g/m²)": "180",
}

TITLE = ("8 Pcs Maternity Yoga Shorts Over the Belly High Waisted Stretch "
         "Workout Biker Shorts with Pockets")

SKCS = {
    "8SetA": "藕色",
    "8SetB": "藏青色",
    "8SetC": "灰色",
}


def main() -> int:
    skcs = []
    for code, color in SKCS.items():
        imgs = sorted((OUT / code / "img").glob("*.jpg"))
        if not imgs:
            raise SystemExit("没有图片: %s" % (OUT / code / "img"))
        skcs.append({
            "ext_code": "BHY-2039-%s" % code,
            "color": color,
            "images": [str(p).replace("\\", "/") for p in imgs],
            "sizes": {
                sz: {
                    "ext_code": "BHY-2039-%s-%s" % (code, sz),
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
        "title": TITLE,
        "title_en": TITLE,
        # 新 pipeline 要求：materialImgUrl 必须显式独立 1:1 图（>=800x800, <=2MB）
        "material_image": str(OUT / "8SetA_material.jpg").replace("\\", "/"),
        "freight_template_id": "HFT-17641354508533933163",
        "shipment_limit_hours": 48,
        "origin": {"countryShortName": "CN", "region2Id": 43000000000006},
        "attributes": ATTRS,
        "size_profile": "pants",
        "size_template_id": SIZE_TPL,
        "size_values": SIZE_VALUES,
        "skcs": skcs,
        "default_volume_cm": [30, 25, 4],
    }
    p = OUT / "spec_2039.json"
    p.write_text(json.dumps(sp, ensure_ascii=False, indent=2), encoding="utf-8")
    print("写出:", p)
    print("  尺码表 %s | $%.2f" % (SIZE_TPL, PRICE))
    for s in skcs:
        print("  %-20s %-6s 图 %d 张" % (s["ext_code"], s["color"], len(s["images"])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
