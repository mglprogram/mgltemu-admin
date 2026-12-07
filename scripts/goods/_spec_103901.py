# -*- coding: utf-8 -*-
"""103901 男士保暖压缩上衣 5 件套 spec（BEL 店铺）。

  BEL-103901-5BBBBhBh  $?   （用户未给价，按 5SetC 同价）
  BEL-103901-5SetC     $40.99

类目 34960 男士运动上衣。
尺码：私有模板 103901（17595961967636）
      衣长 66/69/72/75/78、胸围全围 92/98/104/110/116（腋下×2）、袖长 67/70/73/75/78
重量：840/890/940/990/1040 g

价格：用户只给了 5SetC 的 $40.99？回看需求「货号：BEL-103901-5BBBBhBh/5SetC」后面
      只写一个价格 40.99，两个复色同价。

颜色：5BBBBhBh=黑色（全黑色卡）、5SetC=混合色（决定用不同标准色，避免一色一 SKC 冲突）
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

OUT = Path(r"D:\AI-workplace\TEMU\out\103901")

CAT_ID = 34960
SIZE_TPL = 17595962023802   # 私有模板 103901（S/M/L/XL/XXL）
PRICE = 40.99
WEIGHTS = {"S": 840, "M": 890, "L": 940, "XL": 990, "XXL": 1040}

SIZE_VALUES = {
    "S":   {"衣长": 66, "胸围": 92,  "袖长": 67},
    "M":   {"衣长": 69, "胸围": 98,  "袖长": 70},
    "L":   {"衣长": 72, "胸围": 104, "袖长": 73},
    "XL":  {"衣长": 75, "胸围": 110, "袖长": 75},
    "XXL": {"衣长": 78, "胸围": 116, "袖长": 78},
}

ATTRS = {
    "材质": "聚酯纤维(涤纶）",
    "成分": {"聚酯纤维(涤纶）": 90, "氨纶（Elastane）": 10},
    "里衬成分": "聚酯纤维(涤纶）",
    "风格": "运动",
    "护理说明": "可机洗且不可干洗",
    "类型": "上衣",
    "领型": "圆领",
    "图案": "纯色",
    "是否透明": "否",
    "面料": "高弹",
    "细节": "无",
    "织造方式": "针织(含钩织、毛织面料)",
    "面料纹理1": "绒面/PU",   # 加绒保暖
    "里料纹理": "绒面/PU",
    "面料克重1（g/m²)": "280",
    "面料克重2（g/m²)": "280",
    "里料克重（g/m²)": "280",
    "版型": "紧身",
    "袖长": "长袖",
    "适用人群": "男士",
    "季节": ["秋", "冬"],
    "场景": ["跑步", "训练", "瑜伽"],
    "场合": "运动",
}

TITLE = ("5 Pack Men's Thermal Compression Shirts Long Sleeve Fleece Lined "
         "Base Layer Tops Warm Underwear for Winter Sports")

#: 两个复色 → 标准色
SKCS = {
    "5BBBBhBh": "黑色",
    "5SetC": "混合色",
}


def main() -> int:
    skcs = []
    for code, color in SKCS.items():
        imgs = sorted((OUT / code / "img").glob("*.jpg"))
        if not imgs:
            raise SystemExit("没有图片: %s" % (OUT / code / "img"))
        skcs.append({
            "ext_code": "BEL-103901-%s" % code,
            "color": color,
            "images": [str(p).replace("\\", "/") for p in imgs],
            "sizes": {
                sz: {
                    "ext_code": "BEL-103901-%s-%s" % (code, sz),
                    "price_usd": PRICE,
                    "weight_g": w,
                    "stock": 0,
                } for sz, w in WEIGHTS.items()
            },
        })
    sp = {
        "cat_id": CAT_ID,
        "sites": ["美国站"],
        "warehouses": ["恒信加州3仓", "加州3仓"],
        "title": TITLE,
        "title_en": TITLE,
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
    p = OUT / "spec_103901.json"
    p.write_text(json.dumps(sp, ensure_ascii=False, indent=2), encoding="utf-8")
    print("写出:", p)
    print("  尺码表 %s | $%.2f" % (SIZE_TPL, PRICE))
    for s in skcs:
        print("  %-22s %-6s 图 %d 张" % (s["ext_code"], s["color"], len(s["images"])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
