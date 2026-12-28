# -*- coding: utf-8 -*-
"""KLS 201701-1B（单件收腹带）/ 201701-2B（2 件套收腹带）spec（新 pipeline 口径）。

   BK-201701-1B  $15.99  数量=1件
   BK-201701-2B  $15.99  数量=2件
类目 29116 收腹带，私有尺码表各自独立建（ID 待创建后填）。
销售父规格：颜色=黑色（1001），腰带尺寸=S/M/L/XL/XXL（45720176，size_spec_title）。
重量 S/M/L/XL/XXL = 180/190/200/210/220 g；每货号 6 张图 + 独立 1:1 素材图。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

OUT = Path(r"D:\AI-workplace\TEMU\out\201701-kls")

CAT_ID = 29116
PRICE = 15.99
COLOR = "黑色"
SIZE_SPEC_TITLE = "腰带尺寸"
WEIGHTS = {"S": 180, "M": 190, "L": 200, "XL": 210, "XXL": 220}

# 类目 29116 属性模板（22 项）实际可选值，成分比例之和 = 100%
BASE_ATTRS = {
    "材质": "聚酯纤维(涤纶）",
    "成分": {"聚酯纤维(涤纶)Polyester": 85, "氨纶Elastane": 15},
    "基布成分": "聚酯纤维(涤纶)Polyester",
    "控制水平": "中",
    "闭合类型": "拉链",
    "产品优势": ["瘦身", "减腰", "瘦肚子", "背部支撑"],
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

ITEMS = {
    "1B": {
        "ext_code": "BK-201701-1B",
        "qty": "1件",
        "title": ("1 Pcs Women's Zipper Waist Trainer Belt Adjustable Straps "
                  "Tummy Control Shapewear Black"),
    },
    "2B": {
        "ext_code": "BK-201701-2B",
        "qty": "2件",
        "title": ("2 Pcs Women's Zipper Waist Trainer Belt Adjustable Straps "
                  "Tummy Control Shapewear Black"),
    },
}

# 私有尺码表 businessId，创建后由 --size-ids 传入或这里回填
SIZE_TPLS = {
    "1B": 17596005492989,
    "2B": 17596005492991,
}


def main() -> int:
    size_ids = {k: v for k, v in SIZE_TPLS.items() if v}
    if len(size_ids) < 2:
        raise SystemExit("请先在 SIZE_TPLS 回填两个私有尺码表 businessId")
    out_files = []
    for key, it in ITEMS.items():
        d = OUT / it["ext_code"].split("-", 1)[1]
        imgs = sorted((d / "img").glob("*.jpg"))
        if len(imgs) != 6:
            raise SystemExit("%s 图片数不是 6: %d" % (it["ext_code"], len(imgs)))
        mat = d / "material_1x1.jpg"
        if not mat.is_file():
            raise SystemExit("缺少 1:1 素材图: %s" % mat)
        attrs = dict(BASE_ATTRS)
        attrs["数量"] = it["qty"]
        sp = {
            "cat_id": CAT_ID,
            "sites": ["美国站"],
            "warehouses": ["恒信加州3", "加州3仓"],
            "title": it["title"],
            "title_en": it["title"],
            "size_spec_title": SIZE_SPEC_TITLE,
            "material_image": str(mat).replace("\\", "/"),
            "freight_template_id": "HFT-17641354508533933163",
            "shipment_limit_hours": 48,
            "origin": {"countryShortName": "CN", "region2Id": 43000000000006},
            "attributes": attrs,
            "size_profile": "pants",
            "size_template_id": size_ids[key],
            "size_values": {
                "S":   {"腰围": 64, "裤长": 29},
                "M":   {"腰围": 68, "裤长": 30},
                "L":   {"腰围": 74, "裤长": 31},
                "XL":  {"腰围": 80, "裤长": 32},
                "XXL": {"腰围": 84, "裤长": 33},
            },
            "ext_code": it["ext_code"],
            "color": COLOR,
            "images": [str(p).replace("\\", "/") for p in imgs],
            "default_volume_cm": [30, 25, 4],
            "sizes": {
                sz: {
                    "ext_code": "%s-%s" % (it["ext_code"], sz),
                    "price_usd": PRICE,
                    "weight_g": w,
                    "stock": 0,
                } for sz, w in WEIGHTS.items()
            },
        }
        p = OUT / ("spec_%s.json" % it["ext_code"])
        p.write_text(json.dumps(sp, ensure_ascii=False, indent=2), encoding="utf-8")
        out_files.append(p)
        print("写出:", p, "| 尺码表", size_ids[key], "| 图", len(imgs), "| $%.2f" % PRICE)
    print("汇总:", ";".join(str(p) for p in out_files))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
