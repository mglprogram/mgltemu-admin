# -*- coding: utf-8 -*-
"""KLS 102105 三个新链接（6SetB / 6SetF / 6SetG）—— 每个链接一个 SKC。

  BK-102105-6SetB  $35.99  混合色
  BK-102105-6SetF  $35.99  混合色
  BK-102105-6SetG  $35.99  混合色

用户 2026-12-17：三个新建链接，各自单独一个 SPU，颜色都用混合色
（独立 SPU 互不冲突）；标题/价格/重量沿用上次 KLS 那套。
类目 30467，尺码表 102105（17595983015847）。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

OLD = Path(r"D:\AI-workplace\TEMU\out\102105-kls")
NEW = Path(r"D:\AI-workplace\TEMU\out\102105-kls-singles")

CAT_ID = 30467
SIZE_TPL = 17595983015847
PRICE = 35.99
COLOR = "混合色"
WEIGHTS = {"S": 600, "M": 660, "L": 700, "XL": 740, "XXL": 780}

SIZE_VALUES = {
    "S":   {"衣长": 71,   "胸围": 100, "袖长": 77.5},
    "M":   {"衣长": 72.5, "胸围": 108, "袖长": 79},
    "L":   {"衣长": 74,   "胸围": 116, "袖长": 80.5},
    "XL":  {"衣长": 75.5, "胸围": 126, "袖长": 82},
    "XXL": {"衣长": 77,   "胸围": 134, "袖长": 83.5},
}

ATTRS = {
    "材质": "聚酯纤维(涤纶）",
    "成分": {"聚酯纤维(涤纶）": 100},
    "里衬成分": "聚酯纤维(涤纶）",
    "风格": "运动",
    "护理说明": "可机洗且不可干洗",
    "领型": "连帽",
    "图案": "纯色",
    "是否透明": "否",
    "面料": "微弹",
    "细节": "无",
    "印花类型": "无印花",
    "织造方式": "针织(含钩织、毛织面料)",
    "版型": "宽松",
    "袖长": "长袖",
    "适用人群": "男士",
    "季节": ["春", "夏", "秋"],
    "场景": ["休闲", "徒步&户外"],
    "面料纹理1": "光面",
    "里料纹理": "无里料/无内衬",
    "面料克重1（g/m²)": "180",
    "面料克重2（g/m²)": "180",
    "里料克重（g/m²)": "0",
}

TITLE = ("6 Pcs Mens Fashion Hoodie Set with Built-in Mask Trendy Lightweight "
         "Comfort Quick Dry Breathable Long Sleeve Pullover Hooded Shirts")

CODES = ["6SetB", "6SetF", "6SetG"]


def imgs_for(code: str):
    if code == "6SetG":
        d = OLD / "6SetG" / "img"
    else:
        d = NEW / code / "img"
    ps = sorted(d.glob("*.jpg"))
    if not ps:
        raise SystemExit("没有图片: %s" % d)
    return [str(p).replace("\\", "/") for p in ps]


def main() -> int:
    for code in CODES:
        imgs = imgs_for(code)
        sp = {
            "cat_id": CAT_ID,
            "sites": ["美国站"],
            "warehouses": ["恒信加州3", "加州3仓"],
            "title": TITLE,
            "title_en": TITLE,
            "freight_template_id": "HFT-17641354508533933163",
            "shipment_limit_hours": 48,
            "origin": {"countryShortName": "CN", "region2Id": 43000000000006},
            "attributes": ATTRS,
            "size_profile": "top",
            "size_template_id": SIZE_TPL,
            "size_values": SIZE_VALUES,
            "ext_code": "BK-102105-%s" % code,
            "color": COLOR,
            "images": imgs,
            "default_volume_cm": [30, 25, 5],
            "sizes": {
                sz: {
                    "ext_code": "BK-102105-%s-%s" % (code, sz),
                    "price_usd": PRICE,
                    "weight_g": w,
                    "stock": 0,
                } for sz, w in WEIGHTS.items()
            },
        }
        out = NEW / ("spec_102105-%s.json" % code)
        out.write_text(json.dumps(sp, ensure_ascii=False, indent=2), encoding="utf-8")
        print("写出: %s | %d 张图" % (out.name, len(imgs)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
