# -*- coding: utf-8 -*-
"""KLS 3 个青少年男童新奇服装链接 spec（全新建草稿，绝不提交审核）。

价格统一 $29.99（用户 2026-12-23 确认）。
尺码 13Y/14Y/15Y/16Y = S/M/L/XL，均用类目标准值（specId>0）。
标题避开「童装/儿童/boy/girl」，统一用 Youth / Teen 表述。
属性：适用年龄段=13岁及以上；适用人群=男 / 男青少年（类目模板实际可选值）。

链接 1：102204 6SetA/6SetC，classId 30279 男童新奇 T 恤
  BK-102204-6SetA 黑色 / BK-102204-6SetC 深灰色
  尺码表 17595996433064（衣长 71/72.5/74/76.5、胸围全围 100/108/116/126、袖长 19.5/20.5/21.5/22.5）
  重量 840/880/920/960/1000 g（S/M/L/XL/XXL；本链接用前 4 码）
链接 2：102503 5SetA/5SetB/5SetC，classId 30279 男童新奇 T 恤
  BK-102503-5SetA 藏青色 / BK-102503-5SetB 酒红色 / BK-102503-5SetC 浅灰色
  尺码表 17595996433083（衣长 71/72.5/74/76.5/78、胸围全围 100/108/116/126/134）
  重量 700/750/800/850/900 g（S/M/L/XL/XXL；本链接用前 4 码）
链接 3：102104 5SetA/5SetC，classId 30288 男童新奇帽衫
  BK-102104-5SetA 军绿色 / BK-102104-5SetC 浅蓝色
  尺码表 17595996431710（衣长 71/72.5/74/76.5、胸围全围 100/108/116/126、袖长 19.5/20.5/21.5/22.5）
  重量 700/750/800/850/900 g（S/M/L/XL/XXL；本链接用前 4 码）
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

OUT = Path(r"D:\AI-workplace\TEMU\out\kls-youth")
PRICE = 29.99
SIZES = ["13Y", "14Y", "15Y", "16Y"]
SIZE_VALUES = {
    "13Y": {"衣长": 71,   "胸围": 100, "袖长": 19.5},
    "14Y": {"衣长": 72.5, "胸围": 108, "袖长": 20.5},
    "15Y": {"衣长": 74,   "胸围": 116, "袖长": 21.5},
    "16Y": {"衣长": 76.5, "胸围": 126, "袖长": 22.5},
}

# 30279 男童新奇 T 恤：全必填属性按模板实际可选值
ATTRS_T = {
    "材质": "聚酯纤维(涤纶）",
    "成分": {"聚酯纤维(涤纶）": 100},
    "里衬成分": "聚酯纤维(涤纶)Polyester",
    "风格": "休闲",
    "护理说明": "可机洗且不可干洗",
    "领型": "圆领",
    "图案": "纯色",
    "是否透明": "否",
    "面料": "微弹",
    "细节": "无",
    "印花类型": "无印花",
    "织造方式": "针织(含钩织、毛织面料)",
    "版型": "常规",
    "适用人群": "男",
    "适用年龄段": "13岁及以上",
    "季节": "春/夏/秋",
    "面料纹理1": "光面",
    "里料纹理": "无里料/无内衬",
    "面料克重1（g/m²)": "160",
    "面料克重2（g/m²)": "160",
    "里料克重（g/m²)": "160",
}

# 30288 男童新奇帽衫：比 30279 多「场景」必填；袖长默认为长袖（非必填）
ATTRS_H = {
    "材质": "聚酯纤维(涤纶）",
    "成分": {"聚酯纤维(涤纶）": 100},
    "里衬成分": "聚酯纤维(涤纶)Polyester",
    "风格": "休闲",
    "护理说明": "可机洗且不可干洗",
    "领型": "连帽",
    "图案": "纯色",
    "是否透明": "否",
    "面料": "微弹",
    "细节": "无",
    "印花类型": "无印花",
    "织造方式": "针织(含钩织、毛织面料)",
    "版型": "常规",
    "适用人群": "男青少年",
    "适用年龄段": "13岁及以上",
    "场景": "日常和休闲",
    "季节": "春/夏/秋",
    "面料纹理1": "光面",
    "里料纹理": "无里料/无内衬",
    "面料克重1（g/m²)": "180",
    "面料克重2（g/m²)": "180",
    "里料克重（g/m²)": "180",
}

LINKS = [
    {
        "name": "102204-6Set",
        "cat_id": 30279,
        "size_template_id": 17595996433064,
        "title": ("6 Pcs Youth Quick Dry Short Sleeve T Shirts Crew Neck "
                  "Lightweight Breathable Activewear Teens Casual Tops"),
        "attrs": ATTRS_T,
        "weights": {"13Y": 840, "14Y": 880, "15Y": 920, "16Y": 960},
        "variants": [("102204-6SetA", "黑色"), ("102204-6SetC", "深灰色")],
        "material": "102204-6SetA_material.jpg",
    },
    {
        "name": "102503-5Set",
        "cat_id": 30279,
        "size_template_id": 17595996433083,
        "title": ("5 Pcs Youth Long Sleeve Crew Neck T Shirts Lightweight "
                  "Quick Dry Casual Solid Teens Activewear Tops"),
        "attrs": ATTRS_T,
        "weights": {"13Y": 700, "14Y": 750, "15Y": 800, "16Y": 850},
        "variants": [("102503-5SetA", "藏青色"), ("102503-5SetB", "酒红色"),
                     ("102503-5SetC", "浅灰色")],
        "material": "102503-5SetA_material.jpg",
    },
    {
        "name": "102104-5Set",
        "cat_id": 30288,
        "size_template_id": 17595996431710,
        "title": ("5 Pcs Youth Hooded Long Sleeve T Shirts Lightweight "
                  "Quick Dry Pullover Solid Teens Casual Tops"),
        "attrs": ATTRS_H,
        "weights": {"13Y": 700, "14Y": 750, "15Y": 800, "16Y": 850},
        "variants": [("102104-5SetA", "军绿色"), ("102104-5SetC", "浅蓝色")],
        "material": "102104-5SetA_material.jpg",
    },
]


def imgs_for(code: str):
    ps = sorted((OUT / code / "img").glob("*.jpg"))
    if not ps:
        raise SystemExit("没有图片: %s" % (OUT / code / "img"))
    return [str(p).replace("\\", "/") for p in ps]


def main() -> int:
    for link in LINKS:
        skcs = []
        for code, color in link["variants"]:
            skcs.append({
                "ext_code": "BK-" + code,
                "color": color,
                "images": imgs_for(code),
                "sizes": {
                    sz: {
                        "ext_code": "BK-%s-%s" % (code, sz),
                        "price_usd": PRICE,
                        "weight_g": w,
                        "stock": 0,
                    } for sz, w in link["weights"].items()
                },
            })
        sp = {
            "cat_id": link["cat_id"],
            "sites": ["美国站"],
            "warehouses": ["恒信加州3", "加州3仓"],
            "title": link["title"],
            "title_en": link["title"],
            "material_image": str(OUT / link["material"]).replace("\\", "/"),
            "freight_template_id": "HFT-17641354508533933163",
            "shipment_limit_hours": 48,
            "origin": {"countryShortName": "CN", "region2Id": 43000000000006},
            "attributes": link["attrs"],
            "size_profile": "top",
            "size_template_id": link["size_template_id"],
            "size_values": SIZE_VALUES,
            "skcs": skcs,
            "default_volume_cm": [30, 25, 5],
        }
        p = OUT / ("spec_%s.json" % link["name"])
        p.write_text(json.dumps(sp, ensure_ascii=False, indent=2), encoding="utf-8")
        print("%-14s cat=%s tpl=%s $%.2f %d SKC" % (
            link["name"], link["cat_id"], link["size_template_id"], PRICE, len(skcs)))
        for s in skcs:
            print("   %-22s %-6s 图%d" % (s["ext_code"], s["color"], len(s["images"])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
