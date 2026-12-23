# -*- coding: utf-8 -*-
"""BEL-102104A-3GHL 青少年连帽衫 3 件套 spec（新 pipeline 口径）。

类目 30288 男童新奇帽衫，私有尺码表 102104A-3GHL（17595996443305）。
价格 $29.99（用户 2026-12-23 统一确认）。
重量 S/M/L/XL/XXL = 420/450/480/510/540 g，类目尺码映射 13Y/14Y/15Y/16Y。
标题/属性避开「童装、儿童、boy、girl」，统一 Youth / 青少年。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

OUT = Path(r"D:\AI-workplace\TEMU\out\102104A-3GHL")

CAT_ID = 30288
SIZE_TPL = 17595996443305
PRICE = 29.99
COLOR = "混合色"
WEIGHTS = {"13Y": 420, "14Y": 450, "15Y": 480, "16Y": 510}

SIZE_VALUES = {
    "13Y": {"胸围": 100, "袖长": 19.5},
    "14Y": {"胸围": 108, "袖长": 20.5},
    "15Y": {"胸围": 116, "袖长": 21.5},
    "16Y": {"胸围": 126, "袖长": 22.5},
}

ATTRS = {
    "材质": "聚酯纤维(涤纶）",
    "成分": {"聚酯纤维(涤纶）": 90, "氨纶Elastane": 10},
    "里衬成分": "聚酯纤维(涤纶)Polyester",
    "风格": "休闲",
    "护理说明": "可机洗且不可干洗",
    "图案": "纯色",
    "是否透明": "否",
    "面料": "高弹",
    "细节": "无",
    "印花类型": "无印花",
    "织造方式": "针织(含钩织、毛织面料)",
    "版型": "修身",
    "领型": "连帽",
    "袖长": "长袖",
    "门襟类型": "套头衫",
    "适用人群": "青少年",
    "适用年龄段": "13岁及以上",
    "季节": "四季",
    "场景": ["日常和休闲", "跑步"],
    "面料纹理1": "光面",
    "里料纹理": "无里料/无内衬",
    "面料克重1（g/m²)": "180",
    "面料克重2（g/m²)": "180",
    "里料克重（g/m²)": "180",
}

TITLE = ("3 Pcs Youth Lightweight Hooded Long Sleeve Shirts Thumb Hole "
         "Quick Dry Pullover Hoodies Athletic Workout Casual Tops")


def main() -> int:
    imgs = sorted((OUT / "img").glob("*.jpg"))
    if not imgs:
        raise SystemExit("没有图片（先跑 _prep_102104A_3GHL.py）")
    sp = {
        "cat_id": CAT_ID,
        "sites": ["美国站"],
        "warehouses": ["恒信加州3仓", "加州3仓"],
        "title": TITLE,
        "title_en": TITLE,
        "material_image": str(OUT / "material_1x1.jpg").replace("\\", "/"),
        "freight_template_id": "HFT-17641354508533933163",
        "shipment_limit_hours": 48,
        "origin": {"countryShortName": "CN", "region2Id": 43000000000006},
        "attributes": ATTRS,
        "size_profile": "top",
        "size_template_id": SIZE_TPL,
        "size_values": SIZE_VALUES,
        "ext_code": "BEL-102104A-3GHL",
        "color": COLOR,
        "images": [str(p).replace("\\", "/") for p in imgs],
        "default_volume_cm": [30, 25, 4],
        "sizes": {
            sz: {
                "ext_code": "BEL-102104A-3GHL-%s" % sz,
                "price_usd": PRICE,
                "weight_g": w,
                "stock": 0,
            } for sz, w in WEIGHTS.items()
        },
    }
    p = OUT / "spec_102104A_3GHL.json"
    p.write_text(json.dumps(sp, ensure_ascii=False, indent=2), encoding="utf-8")
    print("写出:", p)
    print("  图 %d 张 | 尺码表 %s | $%.2f | 1:1 素材图" % (len(imgs), SIZE_TPL, PRICE))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
