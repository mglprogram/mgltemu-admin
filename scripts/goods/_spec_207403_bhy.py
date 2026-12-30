# -*- coding: utf-8 -*-
"""BHY 207403-5SetA 女士阳离子运动短裤 5 件套 spec（新 pipeline 口径）。

  BHY-207403-5SetA   $30.99   颜色 混合色（5 条 5 色：紫/浅灰/绿/蓝/深灰，单一 SKC）
类目 34661 女士运动短裤（运动与户外用品 > 运动户外服饰 > 女士运动户外服饰 > 贴身衣和压缩衣 > 女士运动短裤）。
私有尺码表 207403（businessId=17596010285611，classId=6 下装，reusable=False，localSizeSource=1）：
  腰围全围 66/71/76/85/93、臀围全围 93/99/106/114/121、裤长 34/35/36/37/38、裤内长 10/10.5/11/11.5/12
重量 S/M/L/XL/XXL = 600/630/660/690/720 g。
属性按 schema 34661 模板逐个核对（vid 全部存在）；成分 95% 聚酯纤维 + 5% 氨纶（用户明确 95-5）。
素材 6 张全传（主图第一），material_image 独立 1:1 图（主图中心裁 1000x1000）。

用法：
  python scripts/goods/_spec_207403_bhy.py
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

OUT = Path(r"D:\AI-workplace\TEMU\out\207403-bhy")

CAT_ID = 34661
SIZE_TPL = 17596010285611   # _size_207403_bhy.py --create 新建的私有尺码表（name=207403，classId=6）
PRICE = 30.99
COLOR = "混合色"
EXT = "BHY-207403-5SetA"
WEIGHTS = {"S": 600, "M": 630, "L": 660, "XL": 690, "XXL": 720}
FREIGHT_TPL = "HFT-17641354508533933163"   # BHY 通用运费模板（同店历史草稿在用）

SIZE_VALUES = {
    "S":   {"腰围全围": 66, "臀围全围": 93,  "裤长": 34, "裤内长": 10},
    "M":   {"腰围全围": 71, "臀围全围": 99,  "裤长": 35, "裤内长": 10.5},
    "L":   {"腰围全围": 76, "臀围全围": 106, "裤长": 36, "裤内长": 11},
    "XL":  {"腰围全围": 85, "臀围全围": 114, "裤长": 37, "裤内长": 11.5},
    "XXL": {"腰围全围": 93, "臀围全围": 121, "裤长": 38, "裤内长": 12},
}

ATTRS = {
    "材质": "聚酯纤维(涤纶）",
    "成分": {"聚酯纤维(涤纶)Polyester": 95, "氨纶Elastane": 5},
    "风格": "运动",
    "护理说明": "可机洗且不可干洗",
    "类型": "短裤型",
    "图案": "纯色",
    "是否透明": "否",
    "面料": "高弹",
    "细节": "口袋",
    "印花类型": "无印花",
    "织造方式": "针织(含钩织、毛织面料)",
    "面料纹理1": "光面",
    "面料纹理2": "光面",
    "里料纹理": "无里料/无内衬",
    "面料克重1（g/m²)": "180",
    "面料克重2（g/m²)": "180",
    "里料克重（g/m²)": "180",
    "基布成分": "聚酯纤维(涤纶）",
    "是否含PFAS物质": "否",
    "款式来源": "打版款",
    "内里是否加绒": "否",
}

TITLE = ("5 Pcs Women's Athletic Shorts High Waisted Quick Dry Workout "
         "Running Shorts with Pockets Drawstring Casual Lounge Sweat Shorts")


def main() -> int:
    imgs = sorted((OUT / "img").glob("*.jpg"))
    if len(imgs) != 6:
        raise SystemExit("图片数不是 6：%d（先跑 _prep_207403_bhy.py）" % len(imgs))
    mat = OUT / "material_1x1.jpg"
    if not mat.is_file():
        raise SystemExit("缺 material_1x1.jpg（先跑 _prep_207403_bhy.py）")
    sp = {
        "cat_id": CAT_ID,
        "sites": ["美国站"],
        "warehouses": ["恒信加州3", "加州三仓"],
        "title": TITLE,
        "title_en": TITLE,
        "material_image": str(mat).replace("\\", "/"),
        "freight_template_id": FREIGHT_TPL,
        "shipment_limit_hours": 48,
        "origin": {"countryShortName": "CN", "region2Id": 43000000000006},
        "attributes": ATTRS,
        # 尺码表已建好（私有 207403）；size_values 仅作图档留痕，plan/apply 以 size_template_id 为准
        "size_profile": "pants",
        "size_template_id": SIZE_TPL,
        "size_values": SIZE_VALUES,
        "ext_code": EXT,
        "color": COLOR,
        "images": [str(p).replace("\\", "/") for p in imgs],
        "default_volume_cm": [30, 25, 4],
        "sizes": {
            sz: {
                "ext_code": "%s-%s" % (EXT, sz),
                "price_usd": PRICE,
                "weight_g": w,
                "stock": 0,
            } for sz, w in WEIGHTS.items()
        },
    }
    p = OUT / ("spec_%s.json" % EXT)
    p.write_text(json.dumps(sp, ensure_ascii=False, indent=2), encoding="utf-8")
    print("写出:", p)
    print("  标题 %d 字符" % len(TITLE))
    print("  图 %d 张 | 尺码表 %s | $%.2f | 重量 %s" % (len(imgs), SIZE_TPL, PRICE, WEIGHTS))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
