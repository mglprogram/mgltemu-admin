# -*- coding: utf-8 -*-
"""203804 孕妇喇叭裤 8 件套 spec。

  BHY-203804-8SetA  $45.99（用户 2026-12-15 确认）

类目 29434 孕妇运动裤。
尺码：私有模板 203804（17595979578157）
      裤长 96/97/98/99/100、裤内长 70/70.5/71/71.5/72、
      腰围全围 66/70/74/78/82（上腰围×2）、臀围全围 80/84/88/92/96
重量：S/M/L/XL/XXL = 900/950/1000/1050/1100 g（用户 2026-12-15 改）

用户 2026-12-15：原「180g 不加绒」，后改为 **220g**：
  · 面料克重 220 g/m²（原 180）
  · **仍不加绒** ⇒ 里料纹理「无里料/无内衬」、面料纹理「光面」
  · 成分按材质图：85% Polyester + 15% Elastane

⚠ 用户只给了 8SetA 货号；目录里还有 8SetB / 8SetC（空目录）。
  本次只建 8SetA。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

OUT = Path(r"D:\AI-workplace\TEMU\out\203804-8SetA")

#: 三个复色 → 标准色值（用户 2026-12-15 确认）
#: ⚠ 一个颜色只能一个 SKC：多复色必须各用**不同标准色**，
#:   自定义色 specId=0 会导致后台不生成 SKU 行（报 Product SKU List cannot be empty）。
#:   B/C 目录素材与 A 完全相同（MD5 同），故图一样、仅货号与色名不同。
SKCS = {
    "8SetA": "黑色",
    "8SetB": "深灰色",
    "8SetC": "咖啡色",
}

CAT_ID = 29434
SIZE_TPL = 17595979578157
COLOR = "黑色"
PRICE = 45.99   # 用户 2026-12-15 确认
#: 用户 2026-12-15 改：220g，重量 900/950/1000/1050/1100/1150 六档
#: 但草稿只有 5 个尺码（S~XXL），用户确认「5 码取前五个重量」。
WEIGHTS = {"S": 900, "M": 950, "L": 1000, "XL": 1050, "XXL": 1100}

SIZE_VALUES = {
    "S":   {"裤长": 96, "腰围": 66, "臀围": 80},
    "M":   {"裤长": 97, "腰围": 70, "臀围": 84},
    "L":   {"裤长": 98, "腰围": 74, "臀围": 88},
    "XL":  {"裤长": 99, "腰围": 78, "臀围": 92},
    "XXL": {"裤长": 100, "腰围": 82, "臀围": 96},
}

ATTRS = {
    "材质": "聚酯纤维(涤纶）",
    "成分": {"聚酯纤维(涤纶）": 85, "氨纶（Elastane）": 15},
    "里衬成分": "聚酯纤维(涤纶）",
    "季节": ["春", "秋", "冬"],
    "风格": "运动",
    "护理说明": "可机洗且不可干洗",
    "类型": "喇叭褲",             # 这个类目「喇叭褲」用繁体字
    "图案": "纯色",
    "是否透明": "否",
    "面料": "高弹",
    "细节": "无",
    "印花类型": "无印花",
    "织造方式": "针织(含钩织、毛织面料)",
    "面料纹理1": "光面",          # 不加绒
    "里料纹理": "无里料/无内衬",   # 不加绒
    "面料克重1（g/m²)": "220",     # 220g（用户 2026-12-15 改，原 180）
    "里料克重（g/m²)": "0",
    "腰线": "高腰",
    "版型": "宽松",               # 喇叭阔腿
    "廓形": "宽松",
    "长度": "长款",
    "适用人群": "孕产妇",
}

TITLE = ("8 Pcs Maternity Flare Leggings Over the Belly Pregnancy Bootcut "
         "Yoga Pants Stretchy Bell Bottom Lounge Trousers with Pockets")


def main() -> int:
    imgs = sorted((OUT / "img").glob("*.jpg"))
    if not imgs:
        raise SystemExit("没有图片（先跑 _prep_203804.py）")
    skcs = []
    for code, color in SKCS.items():
        d = OUT if code == "8SetA" else (OUT / code / "img")
        imgs = sorted((OUT / "img" if code == "8SetA" else OUT / code / "img").glob("*.jpg"))
        if not imgs:
            raise SystemExit("没有图片: %s" % d)
        skcs.append({
            "ext_code": "BHY-203804-%s" % code,
            "color": color,
            "images": [str(p).replace("\\", "/") for p in imgs],
            "sizes": {
                sz: {
                    "ext_code": "BHY-203804-%s-%s" % (code, sz),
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
        "freight_template_id": "HFT-17641354508533933163",
        "shipment_limit_hours": 48,
        "origin": {"countryShortName": "CN", "region2Id": 43000000000006},
        "attributes": ATTRS,
        "size_profile": "pants",
        "size_template_id": SIZE_TPL,
        "size_values": SIZE_VALUES,
        "skcs": skcs,
        "default_volume_cm": [30, 25, 5],
    }
    p = OUT / "spec_203804-8SetA.json"
    p.write_text(json.dumps(sp, ensure_ascii=False, indent=2), encoding="utf-8")
    print("写出:", p)
    print("  尺码表 %s | $%.2f" % (SIZE_TPL, PRICE))
    for s in skcs:
        print("  %-24s %-6s 图 %d 张" % (s["ext_code"], s["color"], len(s["images"])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
