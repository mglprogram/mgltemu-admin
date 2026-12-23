# -*- coding: utf-8 -*-
"""BHY 102105-3BHL / 3BGR 男童新奇帽衫 3 件套 spec（青少年注意事项口径）。

  BHY-102105-3BHL  黑色   $29.99
  BHY-102105-3BGR  军绿色 $29.99

类目 30288「男童新奇帽衫」，私有尺码表 102105-3B-4size (17595996463228)。
重量 S/M/L/XL = 420/450/480/510 g（用户给定）。
尺码列按类目可选值：13Y/14Y/15Y/16Y（13Y=S, 14Y=M, 15Y=L, 16Y=XL），只保留 4 码。

强制项：
  · 标题不用「童装/儿童/boy/girl」，统一「青少年 / Youth」
  · 适用年龄段 = 13岁及以上
  · 适用人群 = 男（类目必填，且不含禁词）
  · 一个颜色一个 SKC，不同标准色；material_image = 独立 1:1 1000x1000
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

OUT = Path(r"D:\AI-workplace\TEMU\out\102105-3b")

CAT_ID = 30288
SIZE_TPL = 17595996463228
PRICE = 29.99
WEIGHTS = {"13Y": 420, "14Y": 450, "15Y": 480, "16Y": 510}

SIZE_VALUES = {
    "13Y": {"衣长": 71,   "胸围": 100, "袖长": 77.5},
    "14Y": {"衣长": 72.5, "胸围": 108, "袖长": 79},
    "15Y": {"衣长": 74,   "胸围": 116, "袖长": 80.5},
    "16Y": {"衣长": 75.5, "胸围": 126, "袖长": 82},
}

ATTRS = {
    "材质": "聚酯纤维(涤纶）",
    "成分": {"聚酯纤维(涤纶）": 90, "氨纶（Elastane）": 10},
    "里衬成分": "聚酯纤维(涤纶）",
    "风格": "休闲",
    "护理说明": "可机洗且不可干洗",
    "领型": "连帽",
    "图案": "纯色",
    "是否透明": "否",
    "面料": "微弹",
    "细节": "无",
    "印花类型": "无印花",
    "织造方式": "针织(含钩织、毛织面料)",
    "版型": "宽松",
    "袖长": "长袖",
    "适用人群": "男",
    "适用年龄段": "13岁及以上",
    "季节": "四季",
    "场景": ["日常和休闲", "户外"],
    "面料纹理1": "光面",
    "里料纹理": "无里料/无内衬",
    "面料克重1（g/m²)": "180",
    "面料克重2（g/m²)": "180",
    "里料克重（g/m²)": "0",
}

#: 按主图配色选不同标准色，一个颜色只能一个 SKC
SKCS = {
    "3BHL": "黑色",
    "3BGR": "军绿色",
}

TITLE = ("3 Pcs Youth Hooded Face Mask Shirts Long Sleeve Lightweight "
         "Breathable Pullover Hoodie Set for Outdoor Casual Wear")


def main() -> int:
    skcs = []
    for code, color in SKCS.items():
        imgs = sorted((OUT / code / "img").glob("*.jpg"))
        if not imgs:
            raise SystemExit("没有图片: %s" % (OUT / code / "img"))
        skcs.append({
            "ext_code": "BHY-102105-%s" % code,
            "color": color,
            "images": [str(p).replace("\\", "/") for p in imgs],
            "sizes": {
                sz: {
                    "ext_code": "BHY-102105-%s-%s" % (code, sz),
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
        "material_image": str(OUT / "3BHL" / "material_1x1.jpg").replace("\\", "/"),
        "freight_template_id": "HFT-17641354508533933163",
        "shipment_limit_hours": 48,
        "origin": {"countryShortName": "CN", "region2Id": 43000000000006},
        "attributes": ATTRS,
        "size_profile": "top",
        "size_template_id": SIZE_TPL,
        "size_values": SIZE_VALUES,
        "skcs": skcs,
        "default_volume_cm": [30, 25, 4],
    }
    p = OUT / "spec_102105-3b.json"
    p.write_text(json.dumps(sp, ensure_ascii=False, indent=2), encoding="utf-8")
    print("写出:", p)
    print("  尺码表 %s | $%.2f" % (SIZE_TPL, PRICE))
    for s in skcs:
        print("  %-22s %-6s 图 %d 张" % (s["ext_code"], s["color"], len(s["images"])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
