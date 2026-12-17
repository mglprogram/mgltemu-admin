# -*- coding: utf-8 -*-
"""KLS 102105 男士时尚帽衫 6 件套 spec（两个复色，新建链接）。

  BK-102105-6SetA  黑色   $35.99
  BK-102105-6SetG  军绿色 $35.99

类目 30467 男士时尚帽衫（KLS 店铺，端口 53027）。
尺码：私有模板 102105（17595983015847）
      衣长 71/72.5/74/75.5/77、胸围全围 100/108/116/126/134、袖长 77.5/79/80.5/82/83.5
重量：S/M/L/XL/XXL = 600/660/700/740/780 g（用户 2026-12-17）

标题：用户 2026-12-17 给的原文含 Sun Protection / 2026 Valentine's Day Gift
     —— 用户确认「改写规避风险词」⇒ 去掉防晒宣称与节日/礼物词。

⚠ 图片已跳过含 TELALEO / UPF / SPF / wind 的「三块」拼图。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

OUT = Path(r"D:\AI-workplace\TEMU\out\102105-kls")

CAT_ID = 30467
SIZE_TPL = 17595983015847
PRICE = 35.99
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

#: 复色 → 标准色（必须不同，一个颜色只能一个 SKC）
SKCS = {
    "6SetA": "黑色",
    "6SetG": "军绿色",
}

#: 改写后的标题（去 Sun Protection / 2026 Valentine's Day Gift）
TITLE = ("6 Pcs Mens Fashion Hoodie Set with Built-in Mask Trendy Lightweight "
         "Comfort Quick Dry Breathable Long Sleeve Pullover Hooded Shirts")


def main() -> int:
    skcs = []
    for code, color in SKCS.items():
        imgs = sorted((OUT / code / "img").glob("*.jpg"))
        if not imgs:
            raise SystemExit("没有图片: %s" % (OUT / code / "img"))
        skcs.append({
            "ext_code": "BK-102105-%s" % code,
            "color": color,
            "images": [str(p).replace("\\", "/") for p in imgs],
            "sizes": {
                sz: {
                    "ext_code": "BK-102105-%s-%s" % (code, sz),
                    "price_usd": PRICE,
                    "weight_g": w,
                    "stock": 0,
                } for sz, w in WEIGHTS.items()
            },
        })
    sp = {
        "cat_id": CAT_ID,
        "sites": ["美国站"],
        "warehouses": ["恒信加州3", "加州3仓"],   # KLS 店铺可选仓：恒信加州3 / 加州3仓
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
    p = OUT / "spec_102105-kls.json"
    p.write_text(json.dumps(sp, ensure_ascii=False, indent=2), encoding="utf-8")
    print("写出:", p)
    print("  尺码表 %s | $%.2f" % (SIZE_TPL, PRICE))
    for s in skcs:
        print("  %-22s %-6s 图 %d 张" % (s["ext_code"], s["color"], len(s["images"])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
