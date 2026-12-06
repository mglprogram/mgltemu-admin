# -*- coding: utf-8 -*-
"""203220 孕妇短袖+长袖混装 8 件套 spec。

  BHY-203220-8SetA  $40.99

类目 29426 孕妇T恤。
尺码：复用私有模板 203311（17595959152792，短袖口径）
      衣长 66/67/69/70.5/72、胸围全围 86/90/98/104/110（半围×2）、袖长 18/18.5/19.5/20/21
⚠ 标题必须同时含 short sleeve 和 long sleeve 关键词（用户 2026-12-06）。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

OUT = Path(r"D:\AI-workplace\TEMU\out\203220")

CAT_ID = 29426
SIZE_TPL = 17595959152792
PRICE = 40.99
COLOR = "混合色"
WEIGHTS = {"S": 520, "M": 550, "L": 580, "XL": 610, "XXL": 640}

SIZE_VALUES = {
    "S":   {"衣长": 66,   "胸围": 86,  "袖长": 18},
    "M":   {"衣长": 67,   "胸围": 90,  "袖长": 18.5},
    "L":   {"衣长": 69,   "胸围": 98,  "袖长": 19.5},
    "XL":  {"衣长": 70.5, "胸围": 104, "袖长": 20},
    "XXL": {"衣长": 72,   "胸围": 110, "袖长": 21},
}

ATTRS = {
    "材质": "聚酯纤维(涤纶）",
    "成分": {"聚酯纤维(涤纶）": 95, "氨纶（Elastane）": 5},
    "里衬成分": "聚酯纤维(涤纶）",
    "风格": "运动",
    "护理说明": "可机洗且不可干洗",
    "领型": "圆领",
    "图案": "纯色",
    "是否透明": "否",
    "面料": "高弹",
    "细节": "无",
    "印花类型": "无印花",
    "织造方式": "针织(含钩织、毛织面料)",
    "面料纹理1": "光面",
    "里料纹理": "无里料/无内衬",
    "面料克重1（g/m²)": "180",
    "里料克重（g/m²)": "180",
    "版型": "修身",
    "季节": ["春", "夏", "秋"],
    "适用人群": "孕产妇",
}

#: ⚠ 标题必须同时含 Short Sleeve 和 Long Sleeve
TITLE = ("8 Pcs Maternity Tops Short Sleeve and Long Sleeve Mix Crew Neck "
         "Pregnancy Shirts Ruched Casual Workout Clothes")


def main() -> int:
    imgs = sorted((OUT / "img").glob("*.jpg"))
    if not imgs:
        raise SystemExit("没有图片（先跑 _prep_203220.py）")
    sp = {
        "cat_id": CAT_ID,
        "sites": ["美国站"],
        "warehouses": ["恒信加州3", "加州三仓"],
        "title": TITLE,
        "title_en": TITLE,
        "freight_template_id": "HFT-17641354508533933163",
        "shipment_limit_hours": 48,
        "origin": {"countryShortName": "CN", "region2Id": 43000000000006},
        "attributes": ATTRS,
        "size_profile": "top",
        "size_template_id": SIZE_TPL,
        "size_values": SIZE_VALUES,
        "ext_code": "BHY-203220-8SetA",
        "color": COLOR,
        "images": [str(p).replace("\\", "/") for p in imgs],
        "default_volume_cm": [30, 25, 4],
        "sizes": {
            sz: {
                "ext_code": "BHY-203220-8SetA-%s" % sz,
                "price_usd": PRICE,
                "weight_g": w,
                "stock": 0,
            } for sz, w in WEIGHTS.items()
        },
    }
    p = OUT / "spec_203220-8SetA.json"
    p.write_text(json.dumps(sp, ensure_ascii=False, indent=2), encoding="utf-8")
    print("写出:", p)
    print("  图 %d 张 | 尺码表 %s | $%.2f" % (len(imgs), SIZE_TPL, PRICE))
    print("  标题含 Short Sleeve:", "Short Sleeve" in TITLE,
          "| Long Sleeve:", "Long Sleeve" in TITLE)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
