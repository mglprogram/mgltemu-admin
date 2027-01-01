# -*- coding: utf-8 -*-
"""BHY 207310 女士家居服套装（40356）2 条新链接。

链接 A（4件套，6 复色一个 SPU，$30.99，重 433/453/482/510/539）：
   BHY-207310-2C 深棕色 / 2H 浅灰色 / 2B 黑色 / 2BH 深灰色 / 2BC 咖啡色 / 2HC 灰色
链接 B（5件套，单色 3BHC，$35.99，重 450/460/470/480/490）：
   BHY-207310-3BHC 混合色
- 类目 40356 女士家居服套装；尺码表用私有双表 [上衣, 下装]：
    [17596012252194, 17596012251487]
- 成分 85% 聚酯纤维 + 15% 氨纶（用户 2026-12-31：「成分 85-15」）
- 4件套填 4 层面料纹理/里料纹理，5件套填 5 层；克重 180g
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

OUT = Path(r"D:\AI-workplace\TEMU\out\207310-40356")
CAT_ID = 40356
SIZE_TPL_IDS = [17596012252194, 17596012251487]
PRICE_A = 30.99
PRICE_B = 35.99
WEIGHTS_A = {"S": 433, "M": 453, "L": 482, "XL": 510, "XXL": 539}
WEIGHTS_B = {"S": 450, "M": 460, "L": 470, "XL": 480, "XXL": 490}

COLORS = {
    "2C": "深棕色", "2H": "浅灰色", "2B": "黑色",
    "2BH": "深灰色", "2BC": "咖啡色", "2HC": "灰色",
}

TITLE_A = ("4 Pcs Women's Two Piece Lounge Sets Long Sleeve Crop Top Wide Leg "
           "Pants Casual Solid Loungewear Outfits with Pockets")
TITLE_B = ("Women's 3 Piece Lounge Sets Long Sleeve Crop Top Wide Leg Pants "
           "Casual Solid Loungewear Outfits with Pockets")


def make_attrs(layers: int, pieces: str) -> dict:
    a = {
        "材质": "聚酯纤维(涤纶）",
        "成分": {"聚酯纤维(涤纶)Polyester": 85, "氨纶Elastane": 15},
        "基布成分": "聚酯纤维(涤纶)Polyester",
        "风格": "休闲",
        "护理说明": "可机洗且不可干洗",
        "领型": "圆领",
        "类型": "长裤套装",
        "季节": "四季",
        "细节": "口袋",
        "图案": "纯色",
        "适用人群": "成人",
        "是否透明": "否",
        "印花类型": "无印花",
        "面料弹性": "微弹",
        "织造方式": "针织(含钩织、毛织面料)",
        "套装组成件数": pieces,
        "是否有胸垫": "否",
        "是否含PFAS物质": "否",
        "内里是否加绒": "否",
        "款式来源": "打版款",
    }
    for i in range(1, layers + 1):
        a["面料纹理%d" % i] = "光面"
        a["面料纹理%d克重（g/m²)" % i] = "180"
        a["面料纹理%d成分" % i] = {"聚酯纤维(涤纶)Polyester": 85, "氨纶Elastane": 15}
        a["里料纹理%d" % i] = "无里料/无内衬"
        a["里料纹理%d克重（g/m²)" % i] = "180"
    return a


def skc(code, color, weights, price):
    imgs = sorted((OUT / code / "img").glob("*.jpg"))
    if not imgs:
        raise SystemExit("没有图片 %s (先跑 _prep_207310_40356.py)" % code)
    return {
        "ext_code": "BHY-207310-%s" % code,
        "color": color,
        "images": [str(p).replace("\\", "/") for p in imgs],
        "sizes": {
            sz: {
                "ext_code": "BHY-207310-%s-%s" % (code, sz),
                "price_usd": price,
                "weight_g": w,
                "stock": 0,
            } for sz, w in weights.items()
        },
    }


def main() -> int:
    common = {
        "cat_id": CAT_ID,
        "sites": ["美国站"],
        "warehouses": ["恒信加州3", "加州三仓"],
        "freight_template_id": "HFT-17641354508533933163",
        "shipment_limit_hours": 48,
        "origin": {"countryShortName": "CN", "region2Id": 43000000000006},
        "size_template_ids": SIZE_TPL_IDS,
        "default_volume_cm": [30, 25, 5],
    }
    # A: 4件套 6 复色
    skcs_a = [skc(code, COLORS[code], WEIGHTS_A, PRICE_A) for code in
              ("2C", "2H", "2B", "2BH", "2BC", "2HC")]
    sp_a = dict(common)
    sp_a.update({
        "title": TITLE_A, "title_en": TITLE_A,
        "attributes": make_attrs(4, "4件套"),
        "material_image": str(OUT / "2C_material.jpg").replace("\\", "/"),
        "skcs": skcs_a,
    })
    pa = OUT / "spec_BHY-207310-4pack.json"
    pa.write_text(json.dumps(sp_a, ensure_ascii=False, indent=2), encoding="utf-8")
    print("写出:", pa, "| SKC", len(skcs_a))

    # B: 3BHC 5件套
    skc_b = skc("3BHC", "混合色", WEIGHTS_B, PRICE_B)
    sp_b = dict(common)
    sp_b.update({
        "title": TITLE_B, "title_en": TITLE_B,
        "attributes": make_attrs(5, "5件套"),
        "material_image": str(OUT / "3BHC_material.jpg").replace("\\", "/"),
        "skcs": [skc_b],
    })
    pb = OUT / "spec_BHY-207310-3BHC.json"
    pb.write_text(json.dumps(sp_b, ensure_ascii=False, indent=2), encoding="utf-8")
    print("写出:", pb, "| SKC", 1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
