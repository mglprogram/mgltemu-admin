# -*- coding: utf-8 -*-
"""207310 四复色：2B / 2BH / 2C / 2H，一个 SPU 挂 4 个复色。

用户 2026-12-04 口径：
  · 类目 31932 女士运动上装和下装套装
  · **套装组成件数 = 4件套**（图上标 2 Piece，按用户指示以属性为准）
  · 图片：主图用抹掉品牌词 Dalavch Lounge 的版本

尺码表：复用已提交 207310 那对私有双表
  17595945918203（207310-上衣，classId=5）
  17595945920004（207310-下装，classId=6）
  套装类目 classId=16 不允许 createSizeSpec，必须双表。

颜色取标准值（一个颜色一个 SKC）：
  2B=黑色  2BH=深灰色  2C=深棕色  2H=浅灰色
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

OUT = Path(r"D:\AI-workplace\TEMU\out\207310-4color")

CAT_ID = 31932
SIZE_TPL_IDS = [17595945918203, 17595945920004]

COLORS = {"2B": "黑色", "2BH": "深灰色", "2C": "深棕色", "2H": "浅灰色"}

WEIGHTS = {"S": 360, "M": 400, "L": 450, "XL": 500, "XXL": 560}
PRICE = 30.99

ATTRS = {
    "材质": "聚酯纤维(涤纶）",
    "成分": {"聚酯纤维(涤纶)Polyester": 95, "氨纶Elastane": 5},
    "基布成分": "聚酯纤维(涤纶)Polyester",
    "风格": "优雅专项",
    "护理说明": "可机洗且不可干洗",
    "领型": "圆领",
    "面料": "微弹",
    "是否透明": "否",
    "图案": "纯色",
    "季节": "春/夏/秋",
    "细节": "口袋",
    "印花类型": "无印花",
    "织造方式": "针织(含钩织、毛织面料)",
    "类型": "套装",
    "套装组成件数": "4件套",        # ← 用户指定
    "套装类型": "裤子",
    "下装类型": "裤子",
    "面料纹理1": "光面",
    "面料纹理2": "光面",
    "面料纹理3": "光面",
    "面料纹理4": "光面",
    "面料纹理1克重（g/m²)": "180",
    "面料纹理2克重（g/m²)": "180",
    "面料纹理3克重（g/m²)": "180",
    "面料纹理4克重（g/m²)": "180",
    "面料纹理1成分": {"聚酯纤维(涤纶)Polyester": 95, "氨纶Elastane": 5},
    "面料纹理2成分": {"聚酯纤维(涤纶)Polyester": 95, "氨纶Elastane": 5},
    "面料纹理3成分": {"聚酯纤维(涤纶)Polyester": 95, "氨纶Elastane": 5},
    "面料纹理4成分": {"聚酯纤维(涤纶)Polyester": 95, "氨纶Elastane": 5},
    "里料纹理1": "无里料/无内衬",
    "里料纹理2": "无里料/无内衬",
    "里料纹理3": "无里料/无内衬",
    "里料纹理4": "无里料/无内衬",
}

TITLE = ("4 Pcs Womens Two Piece Lounge Sets Long Sleeve Top Wide Leg Pants "
         "Casual Solid Outfits With Pockets")


def main() -> int:
    skcs = []
    for code, color in COLORS.items():
        img_dir = OUT / code / "img"
        imgs = sorted(img_dir.glob("*.jpg"))
        if not imgs:
            raise SystemExit("没有图片: %s（先跑 _prep_207310_4color.py）" % img_dir)
        skcs.append({
            "ext_code": "BHY-207310-%s" % code,
            "color": color,
            "images": [str(p).replace("\\", "/") for p in imgs],
            "sizes": {
                sz: {
                    "ext_code": "BHY-207310-%s-%s" % (code, sz),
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
        "size_template_ids": SIZE_TPL_IDS,
        "skcs": skcs,
        "default_volume_cm": [30, 25, 4],
    }

    p = OUT / "spec_207310-4color.json"
    p.write_text(json.dumps(sp, ensure_ascii=False, indent=2), encoding="utf-8")
    print("写出:", p)
    for s in skcs:
        print("  %-22s %-6s 图 %d 张  SKU %d"
              % (s["ext_code"], s["color"], len(s["images"]), len(s["sizes"])))
    print("件数:", ATTRS["套装组成件数"], "| 尺码表:", SIZE_TPL_IDS, "| 价格 $%.2f" % PRICE)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
