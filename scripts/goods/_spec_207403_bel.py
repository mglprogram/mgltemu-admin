# -*- coding: utf-8 -*-
"""BEL 207403-5SetA 女士阳离子运动短裤 5 件套 spec（新 pipeline 口径）。

货号 BEL-207403-5SetA，$30.99 / 全码同价；重量 S/M/L/XL/XXL = 600/630/660/690/720 g。
类目 34661 女士运动短裤（运动与户外用品 > 运动户外服饰 > 女士运动户外服饰 >
贴身衣和压缩衣 > 女士运动短裤；cat1=31148 cat2=34516 cat3=34517 cat4=34659 cat5=34661）。
颜色：混合色（5 条 5 色：紫/浅灰/绿/蓝/深灰），单一 SKC。
尺码表：私有 207403（out\\207403-bel\\size_result.json 的 businessId），classId=6 下装，四要素
  腰围全围 66/71/76/85/93、臀围全围 93/99/106/114/121、
  裤长 34/35/36/37/38、裤内长 10/10.5/11/11.5/12（详见 _size_207403_bel.py）。
图片 6 张按 _prep_207403_bel.py 顺序（主图第一）；material_image 独立 1:1 1000x1000。
⚠ 不写 size_values：尺码已由私有表 207403 承载，避免 size 阶段按三要素 pants 口径误建新表。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

OUT = Path(r"D:\AI-workplace\TEMU\out\207403-bel")
SIZE_RESULT = OUT / "size_result.json"

CAT_ID = 34661
EXT_CODE = "BEL-207403-5SetA"
PRICE = 30.99
COLOR = "混合色"
WEIGHTS = {"S": 600, "M": 630, "L": 660, "XL": 690, "XXL": 720}

# 类目 34661 模板（templateId=128720）实际可选值，成分为用户明确 95-5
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
IMAGE_ORDER = [
    "01_main_5colors_model.jpg",
    "02_five_models_layout.jpg",
    "03_darkgray_curvy_model.jpg",
    "04_green_pocket.jpg",
    "05_gray_outdoor.jpg",
    "06_amazon_9149mbM_XwL.jpg",
]


def main() -> int:
    if not SIZE_RESULT.is_file():
        raise SystemExit("缺少 %s（先跑 _size_207403_bel.py --create）" % SIZE_RESULT)
    sr = json.loads(SIZE_RESULT.read_text(encoding="utf-8"))
    if not sr.get("ok") or not sr.get("businessId"):
        raise SystemExit("尺码表结果文件异常: %s" % sr)
    size_tpl = int(sr["businessId"])

    img_dir = OUT / "img"
    imgs = [img_dir / n for n in IMAGE_ORDER]
    missing = [str(p) for p in imgs if not p.is_file()]
    if missing:
        raise SystemExit("缺图（先跑 _prep_207403_bel.py）: %s" % missing)
    extra = sorted(p.name for p in img_dir.glob("*.jpg") if p.name not in IMAGE_ORDER)
    if extra:
        raise SystemExit("img 目录多出未排入 spec 的图: %s" % extra)

    material = OUT / "material_1x1.jpg"
    if not material.is_file():
        raise SystemExit("缺少 material_1x1.jpg")

    sp = {
        "cat_id": CAT_ID,
        "sites": ["美国站"],
        "warehouses": ["恒信加州3仓", "加州3仓"],
        "title": TITLE,
        "title_en": TITLE,
        "material_image": str(material).replace("\\", "/"),
        "freight_template_id": "HFT-17641354508533933163",
        "shipment_limit_hours": 48,
        "origin": {"countryShortName": "CN", "region2Id": 43000000000006},
        "attributes": ATTRS,
        "size_profile": "pants",
        "size_template_id": size_tpl,
        "ext_code": EXT_CODE,
        "color": COLOR,
        "images": [str(p).replace("\\", "/") for p in imgs],
        "default_volume_cm": [30, 25, 5],
        "sizes": {
            sz: {
                "ext_code": "%s-%s" % (EXT_CODE, sz),
                "price_usd": PRICE,
                "weight_g": w,
                "stock": 0,
            } for sz, w in WEIGHTS.items()
        },
    }
    p = OUT / ("spec_%s.json" % EXT_CODE)
    p.write_text(json.dumps(sp, ensure_ascii=False, indent=2), encoding="utf-8")
    print("写出:", p)
    print("  图 %d 张 | 私有尺码表 %s | $%.2f | 颜色=%s | 属性 %d 项"
          % (len(imgs), size_tpl, PRICE, COLOR, len(ATTRS)))
    print("  标题长度 %d 字符" % len(TITLE))
    print("  重量:", " / ".join("%s=%sg" % (k, v) for k, v in WEIGHTS.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
