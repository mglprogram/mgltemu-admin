# -*- coding: utf-8 -*-
"""207203：女士紧身短袖（短款），两个货号各一个 SPU。

  BHY-207203-5SetA   $30.99
  BHY-207203-10SetA  $40.99

类目 31909（女士休闲运动T恤）。
尺码 207203 = 17595954106505：衣长 52/53/54/56/57、胸围全围 82/86/92/98/104、袖长 16/16.5/17/17.5/18
     —— 胸围为工厂表**半围 ×2** 换算（用户 2026-12-03 确认）。

版型：实物是紧身短款 ⇒ 廓形=修身、版型=修身、长度=短款、面料=高弹。
颜色：色卡为灰褐/黑/白/浅蓝/藕粉混装 ⇒ 标准值「花色」。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

OUT = Path(r"D:\AI-workplace\TEMU\out\207203-spu")

CAT_ID = 31909
SIZE_TPL = 17595954106505      # 私有模板「207203」
COLOR = "花色"

SIZE_VALUES = {
    "S":   {"衣长": 52, "胸围": 82, "袖长": 16},
    "M":   {"衣长": 53, "胸围": 86, "袖长": 16.5},
    "L":   {"衣长": 54, "胸围": 92, "袖长": 17},
    "XL":  {"衣长": 56, "胸围": 98, "袖长": 17.5},
    "XXL": {"衣长": 57, "胸围": 104, "袖长": 18},
}

WEIGHTS = {
    5:  {"S": 300, "M": 315, "L": 330, "XL": 350, "XXL": 370},
    10: {"S": 560, "M": 590, "L": 620, "XL": 660, "XXL": 700},
}

ATTRS = {
    "材质": "聚酯纤维(涤纶）",
    "成分": {"聚酯纤维(涤纶)Polyester": 92, "氨纶Elastane": 8},
    "基布成分": "聚酯纤维(涤纶)Polyester",
    "风格": "运动",
    "护理说明": "可机洗且不可干洗",
    "领型": "圆领",
    "面料": "高弹",
    "是否透明": "否",
    "图案": "纯色",
    "季节": ["春/夏/秋"],
    "细节": "无",
    "印花类型": "无印花",
    "织造方式": "针织(含钩织、毛织面料)",
    "面料纹理1": "光面",
    "里料纹理": "无里料/无内衬",
    "面料克重1（g/m²)": "180",
    "袖长": "短袖",
    "袖型": "常规袖/直筒袖",
    "廓形": "修身",
    "版型": "修身",
    "长度": "短款",
}

SKUS = {"5SetA": (5, 30.99), "10SetA": (10, 40.99)}

TITLE_FMT = ("%d Pcs Womens Slim Fit Crop T Shirts Crew Neck Short Sleeve "
             "Stretch Tight Workout Yoga Active Tops")


def main() -> int:
    for suffix, (pcs, price) in SKUS.items():
        img_dir = OUT / suffix / "img"
        imgs = sorted(img_dir.glob("*.jpg"))
        if not imgs:
            raise SystemExit("没有图片: %s（先跑 _prep_207203_spu.py）" % img_dir)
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
            "ext_code": "BHY-207203-%s" % suffix,
            "color": COLOR,
            "images": [str(p).replace("\\", "/") for p in imgs],
            "default_volume_cm": [30, 25, 4],
            "sizes": {
                sz: {
                    "ext_code": "BHY-207203-%s-%s" % (suffix, sz),
                    "price_usd": price,
                    "weight_g": WEIGHTS[pcs][sz],
                    "stock": 0,
                } for sz in SIZE_VALUES
            },
        }
        out = OUT / ("spec_207203-%s.json" % suffix)
        out.write_text(json.dumps(sp, ensure_ascii=False, indent=2), encoding="utf-8")
        print("%-14s %2d 件 $%.2f 图 %d 张 → %s"
              % (sp["ext_code"], pcs, price, len(sp["images"]), out.name))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
