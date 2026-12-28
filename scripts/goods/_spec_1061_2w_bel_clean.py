# -*- coding: utf-8 -*-
"""BEL BEL-1061-2W 2 件装男士白色长袖速干 T 恤 spec（7 张干净图口径）。

  BEL-1061-2W  $19.99
类目 33958 男士运动上衣，私有尺码表 17596005183299（BEL-1061-2W）。
  胸围全围 98/104/112/120/128、衣长 71/73/75/77/80、袖长 63/64/65/66/67
重量 S/M/L/XL/XXL = 280/300/320/340/360 g
颜色：白色（类目标准色，单一 SKC）；material_image 独立 1:1 1000x1000。
2026-12-28 lead 指示移除带「NoFunNull」品牌字的 .webp 图 → 只保留 7 张干净 3:4 轮播图。
原地更新草稿 47897067377（--draft-id 47897067377 --apply）。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

OUT = Path(r"D:\AI-workplace\TEMU\out\bel-1061-2w")

CAT_ID = 33958
SIZE_TPL = 17596005183299
PRICE = 19.99
COLOR = "白色"
WEIGHTS = {"S": 280, "M": 300, "L": 320, "XL": 340, "XXL": 360}

SIZE_VALUES = {
    "S":   {"衣长": 71, "胸围": 98,  "袖长": 63},
    "M":   {"衣长": 73, "胸围": 104, "袖长": 64},
    "L":   {"衣长": 75, "胸围": 112, "袖长": 65},
    "XL":  {"衣长": 77, "胸围": 120, "袖长": 66},
    "XXL": {"衣长": 80, "胸围": 128, "袖长": 67},
}

ATTRS = {
    "材质": "针织面料",
    "成分": {"聚酯纤维(涤纶）": 90, "氨纶（Spandex）": 10},
    "风格": "运动",
    "护理说明": "可机洗且不可干洗",
    "类型": "上衣",
    "领型": "圆领",
    "面料": "微弹",
    "是否透明": "否",
    "图案": "纯色",
    "细节": "无",
    "袖长": "长袖",
    "腰带": "否",
    "场景": ["徒步&户外", "钓鱼", "日常和休闲"],
    "适用人群": "男士",
    "季节": "夏",
    "场合": "运动",
    "版型": "常规",
    "特殊功能": ["透气", "轻便", "吸湿排汗"],
    "袖型": "常规袖/直筒袖",
    "门襟类型": "套头衫",
    "织造方式": "针织(含钩织、毛织面料)",
    "面料纹理1": "光面",
    "里料纹理": "无里料/无内衬",
    "面料克重1（g/m²)": "160",
}

TITLE = ("2 Pack Men's Long Sleeve Quick Dry Breathable Outdoor Performance "
         "T Shirts White Lightweight Crew Neck Active Casual Tee")


def main() -> int:
    imgs = sorted((OUT / "img").glob("*.jpg"))
    if len(imgs) != 7:
        raise SystemExit("期望 7 张干净图，实际 %d 张（先跑 _prep_1061_2w_bel_clean.py）" % len(imgs))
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
        "ext_code": "BEL-1061-2W",
        "color": COLOR,
        "images": [str(p).replace("\\", "/") for p in imgs],
        "default_volume_cm": [30, 25, 4],
        "sizes": {
            sz: {
                "ext_code": "BEL-1061-2W-%s" % sz,
                "price_usd": PRICE,
                "weight_g": w,
                "stock": 0,
            } for sz, w in WEIGHTS.items()
        },
    }
    p = OUT / "spec_BEL-1061-2W_clean.json"
    p.write_text(json.dumps(sp, ensure_ascii=False, indent=2), encoding="utf-8")
    print("写出:", p)
    print("  图 %d 张 | 尺码表 %s | $%.2f" % (len(imgs), SIZE_TPL, PRICE))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
