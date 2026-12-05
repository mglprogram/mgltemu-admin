# -*- coding: utf-8 -*-
"""102105 大码男装卫衣：9 个货号，按件数分 2 个 SPU 组。

  3件套：3BGR / 3BHL / 3SetC  $30.99  （一个 SPU，3 个复色）
  6件套：6SetA / 6SetB / 6SetC / 6SetD / 6SetE  $40.99（一个 SPU，5 个复色）

类目 40258 大码男士时尚卫衣。
尺码：0XL/1XL/2XL = 工厂 L/XL/XXL，衣长 74/75.5/77、胸围全围 116/126/134、袖长 80.5/82/83.5
     —— 胸围半围 ×2（用户 2026-12-05 确认）。私有模板 102105-plus=17595957920077。
⚠ 标题必须含「大码」英文 ⇒ **Plus Size**。
⚠ 避开违禁词 UPF / sun protection / windproof / TELALEO（图片已跳过含词图）。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

OUT = Path(r"D:\AI-workplace\TEMU\out\102105-plus")

CAT_ID = 40258
SIZE_TPL = 17595957920077

#: TEMU 尺码 → SKU 货号后缀（用户：0XL/1XL/2XL → L/XL/XXL）
SIZE_TO_SKU = {"0XL": "L", "1XL": "XL", "2XL": "XXL"}
WEIGHTS = {"0XL": 420, "1XL": 450, "2XL": 480}
#: ⚠ 一个颜色只能一个 SKC：多复色必须用**不同的标准色值**，
#:   否则自定义色 specId=0 → 后台不生成 SKU 行 → 报「Product SKU List cannot be empty」
#:   （2026-12-05 实测）。按各色卡主色取标准值。
COLOR_OF = {
    "3BGR":  "军绿色",   # 军绿+红+黑
    "3BHL":  "藏青色",   # 黑灰藏青
    "3SetC": "浅绿色",   # 浅蓝绿棕
    "6SetA": "黑色",     # 黑灰藏青
    "6SetB": "军绿色",   # 军绿红黑
    "6SetC": "深灰色",   # 黑灰藏青
    "6SetD": "浅棕色",   # 蓝绿棕
    "6SetE": "灰色",     # 军绿红黑
}
COLOR = "混合色"

SIZE_VALUES = {
    "0XL": {"衣长": 74, "胸围": 116, "袖长": 80.5},
    "1XL": {"衣长": 75.5, "胸围": 126, "袖长": 82},
    "2XL": {"衣长": 77, "胸围": 134, "袖长": 83.5},
}

ATTRS = {
    "材质": "聚酯纤维(涤纶）",
    "成分": {"聚酯纤维(涤纶)": 100},   # 这个类目成分值不带英文后缀
    # 这个类目没有「基布成分」，不要写
    "里衬成分": "聚酯纤维(涤纶)",
    "风格": "运动",
    "护理说明": "可机洗且不可干洗",
    "领型": "连帽",
    "类型": "运动衫&连帽衫",
    "细节": "无",
    "图案": "纯色",
    "是否透明": "否",
    "印花类型": "无印花",
    "织造方式": "针织(含钩织、毛织面料)",
    "面料": "微弹",
    "版型": "宽松",
    "袖长": "长袖",
    "适用人群": "男士",
    "面料纹理1": "光面",
    "里料纹理": "无里料/无内衬",
    "面料克重1（g/m²)": "180",
    "里料克重（g/m²)": "180",
}

GROUPS = {
    "3Set": (30.99, ["3BGR", "3BHL", "3SetC"]),
    "6Set": (40.99, ["6SetA", "6SetB", "6SetC", "6SetD", "6SetE"]),
}

TITLE_FMT = ("%d Pack Plus Size Mens Hoodies Long Sleeve Lightweight "
             "Breathable Quick Dry Workout Training Pullover Hooded Shirts")


def imgs_for(code: str) -> list[str]:
    d = OUT / code / "img"
    ps = sorted(d.glob("*.jpg"))
    if not ps:
        raise SystemExit("没有图片: %s（先跑 _prep_102105_plus.py）" % d)
    return [str(p).replace("\\", "/") for p in ps]


def main() -> int:
    for tag, (price, codes) in GROUPS.items():
        pcs = int(tag[0])
        title = TITLE_FMT % pcs
        skcs = []
        for code in codes:
            skcs.append({
                "ext_code": "BHY-102105-%s" % code,
                "color": COLOR_OF.get(code, COLOR),
                "images": imgs_for(code),
                "sizes": {
                    sz: {
                        "ext_code": "BHY-102105-%s-%s" % (code, SIZE_TO_SKU[sz]),
                        "price_usd": price,
                        "weight_g": WEIGHTS[sz],
                        "stock": 0,
                    } for sz in SIZE_VALUES
                },
            })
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
            "skcs": skcs,
            "default_volume_cm": [30, 25, 5],
        }
        p = OUT / ("spec_102105-%s.json" % tag)
        p.write_text(json.dumps(sp, ensure_ascii=False, indent=2), encoding="utf-8")
        print("%s $%.2f %d 个复色 -> %s" % (tag, price, len(skcs), p.name))
        for s in skcs:
            print("   %-22s 图%d SKU=%s" % (
                s["ext_code"], len(s["images"]),
                ",".join(v["ext_code"].split("-")[-1] for v in s["sizes"].values())))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
