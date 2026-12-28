# -*- coding: utf-8 -*-
"""BEL BEL-201701-1B / BEL-201701-2B 收腹带 spec（新 pipeline 口径）。

类目 29116 收腹带，共享私有尺码表 17596005446021（201701）：
  腰围全围（腹围-拉链款）64/68/74/80/84，裤长（高度）29/30/31/32/33
销售规格：父规格1=颜色（黑色），父规格2=腰带尺寸（S/M/L/XL/XXL）
重量 S/M/L/XL/XXL = 180/190/200/210/220 g
价格：$15.99；全传 6 张图（含 HOPLYNN 品牌字与功效文案，用户决定不筛）
material_image 独立 1:1 1000x1000（从主图中心裁）。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

OUT_BASE = Path(r"D:\AI-workplace\TEMU\out")

CAT_ID = 29116
SIZE_TPL = 17596005446021
PRICE = 15.99
COLOR = "黑色"
SIZE_SPEC_TITLE = "腰带尺寸"
WEIGHTS = {"S": 180, "M": 190, "L": 200, "XL": 210, "XXL": 220}

SIZE_VALUES = {
    "S":   {"腰围": 64, "裤长": 29},
    "M":   {"腰围": 68, "裤长": 30},
    "L":   {"腰围": 74, "裤长": 31},
    "XL":  {"腰围": 80, "裤长": 32},
    "XXL": {"腰围": 84, "裤长": 33},
}

# 类目 29116 模板 150891 实际可选值（成分之和 100%）
ATTRS = {
    "材质": "聚酯纤维(涤纶）",
    "成分": {"聚酯纤维(涤纶)Polyester": 85, "氨纶Elastane": 15},
    "基布成分": "聚酯纤维(涤纶)Polyester",
    "控制水平": "中",
    "闭合类型": "拉链",
    "产品优势": ["瘦身", "减腰", "瘦肚子", "背部支撑"],
    "数量": "1件",
    "织造方式": "针织(含钩织、毛织面料)",
    "护理说明": "手洗",
    "面料纹理1": "光面",
    "面料纹理2": "光面",
    "里料纹理": "无里料/无内衬",
    "面料克重1（g/m²)": "180",
    "面料克重2（g/m²)": "180",
    "里料克重（g/m²)": "180",
    "内里是否加绒": "否",
    "是否含PFAS物质": "否",
}

TITLES = {
    "BEL-201701-1B": (
        "Women's ZIP WAIST TRAINER CORSET Neoprene Tummy Control Waist "
        "Cincher Belt Slimming Shapewear with Double Straps Black"
    ),
    "BEL-201701-2B": (
        "2 Pcs Women's ZIP WAIST TRAINER CORSET Neoprene Tummy Control "
        "Waist Cincher Belt Slimming Shapewear with Double Straps Black"
    ),
}


def main() -> int:
    for ext_code, spu in (("BEL-201701-1B", "bel-201701-1b"),
                          ("BEL-201701-2B", "bel-201701-2b")):
        out = OUT_BASE / spu
        imgs = sorted((out / "img").glob("*.jpg"))
        if len(imgs) != 6:
            raise SystemExit("%s 期望 6 张图，实际 %d 张（先跑 _prep_201701_bel.py）"
                             % (ext_code, len(imgs)))
        attrs = dict(ATTRS)
        attrs["数量"] = "2件" if ext_code.endswith("2B") else "1件"
        sp = {
            "cat_id": CAT_ID,
            "sites": ["美国站"],
            "warehouses": ["恒信加州3仓", "加州3仓"],
            "title": TITLES[ext_code],
            "title_en": TITLES[ext_code],
            "material_image": str(out / "material_1x1.jpg").replace("\\", "/"),
            "freight_template_id": "HFT-17641354508533933163",
            "shipment_limit_hours": 48,
            "origin": {"countryShortName": "CN", "region2Id": 43000000000006},
            "attributes": attrs,
            "size_profile": "pants",
            "size_spec_title": SIZE_SPEC_TITLE,
            "size_template_id": SIZE_TPL,
            "size_values": SIZE_VALUES,
            "ext_code": ext_code,
            "color": COLOR,
            "images": [str(p).replace("\\", "/") for p in imgs],
            "default_volume_cm": [30, 25, 4],
            "sizes": {
                sz: {
                    "ext_code": "%s-%s" % (ext_code, sz),
                    "price_usd": PRICE,
                    "weight_g": w,
                    "stock": 0,
                } for sz, w in WEIGHTS.items()
            },
        }
        p = out / ("spec_%s.json" % ext_code)
        p.write_text(json.dumps(sp, ensure_ascii=False, indent=2), encoding="utf-8")
        print("写出:", p)
        print("  图 %d 张 | 尺码表 %s | $%.2f | 销售规格 颜色=%s + %s"
              % (len(imgs), SIZE_TPL, PRICE, COLOR, SIZE_SPEC_TITLE))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
