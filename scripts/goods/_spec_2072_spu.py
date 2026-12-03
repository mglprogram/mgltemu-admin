# -*- coding: utf-8 -*-
"""2072：女士宽松大T，两个货号各一个 SPU。

  BHY-2072-5SetA   $30.99   5 件装
  BHY-2072-10SetA  $40.99   10 件装

类目 31909（女士休闲运动T恤）。
尺码：S/M/L/XL/XXL，衣长 72/73/74/75/77、胸围 108/114/120/126/132、袖长 23/23.5/24/24.5/25.5
     —— **胸围不乘 2**（用户 2026-12-03 明确）。模板 2072 = 17595953984697。

颜色：色卡是黑/酒红/浅蓝/藕粉/白混装，用标准值「花色」。
     （31909 无「混合色」；用自定义色会导致后台不生成 SKU 行，已踩过）
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

OUT = Path(r"D:\AI-workplace\TEMU\out\2072-spu")

CAT_ID = 31909
SIZE_TPL = 17595953984697        # 私有模板「2072」，五码
COLOR = "花色"                    # 标准值，保证 SKU 行能渲染

SIZE_VALUES = {
    "S":   {"衣长": 72, "胸围": 108, "袖长": 23},
    "M":   {"衣长": 73, "胸围": 114, "袖长": 23.5},
    "L":   {"衣长": 74, "胸围": 120, "袖长": 24},
    "XL":  {"衣长": 75, "胸围": 126, "袖长": 24.5},
    "XXL": {"衣长": 77, "胸围": 132, "袖长": 25.5},
}

#: 各尺码重量（宽松大T，按件数线性递增）
WEIGHTS = {
    5:  {"S": 480, "M": 500, "L": 525, "XL": 550, "XXL": 580},
    10: {"S": 900, "M": 940, "L": 980, "XL": 1030, "XXL": 1080},
}

ATTRS = {
    "材质": "聚酯纤维(涤纶）",
    "成分": {"聚酯纤维(涤纶)Polyester": 100},
    "基布成分": "聚酯纤维(涤纶)Polyester",
    "风格": "运动",
    "护理说明": "可机洗且不可干洗",
    "领型": "圆领",
    "面料": "微弹",
    "是否透明": "否",
    "图案": "纯色",
    "季节": ["春/夏/秋"],
    "细节": "无",
    "印花类型": "无印花",
    "织造方式": "针织(含钩织、毛织面料)",
    "面料纹理1": "光面",
    "里料纹理": "无里料/无内衬",
    "面料克重1（g/m²)": "160",
    "袖长": "短袖",
    "袖型": "常规袖/直筒袖",
    "廓形": "大码",       # 这款是 oversized
    "长度": "常规款",
}

#: 货号 → (件数, 价格)
SKUS = {
    "5SetA":  (5, 30.99),
    "10SetA": (10, 40.99),
}

TITLE_FMT = ("%d Pcs Womens Oversized T Shirts Crew Neck Short Sleeve Loose Fit "
             "Casual Workout Yoga Active Tops")


def main() -> int:
    for suffix, (pcs, price) in SKUS.items():
        img_dir = OUT / suffix / "img"
        imgs = sorted(img_dir.glob("*.jpg"))
        if not imgs:
            raise SystemExit("没有图片: %s（先跑 _prep_2072_spu.py）" % img_dir)
        title = TITLE_FMT % pcs
        sp = {
            "cat_id": CAT_ID,
            "sites": ["美国站"],
            "warehouses": ["恒信加州3", "加州三仓"],
            "title": title,
            "title_en": title,
            "freight_template_id": "HFT-17641354508533933163",
            "shipment_limit_hours": 48,
            "origin": {"countryShortName": "CN", "region2Id": 43000000000006},
            "attributes": ATTRS,
            "size_profile": "top",
            "size_template_id": SIZE_TPL,
            "size_values": SIZE_VALUES,
            "ext_code": "BHY-2072-%s" % suffix,
            "color": COLOR,
            "images": [str(p).replace("\\", "/") for p in imgs],
            "default_volume_cm": [30, 25, 5],
            "sizes": {
                sz: {
                    "ext_code": "BHY-2072-%s-%s" % (suffix, sz),
                    "price_usd": price,
                    "weight_g": WEIGHTS[pcs][sz],
                    "stock": 0,
                } for sz in SIZE_VALUES
            },
        }
        out = OUT / ("spec_2072-%s.json" % suffix)
        out.write_text(json.dumps(sp, ensure_ascii=False, indent=2), encoding="utf-8")
        print("%-8s %2d 件 $%.2f 图 %d 张 → %s"
              % (sp["ext_code"], pcs, price, len(sp["images"]), out.name))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
