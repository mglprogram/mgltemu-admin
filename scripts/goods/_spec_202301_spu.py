# -*- coding: utf-8 -*-
"""202301：按**件数**拆 4 个 SPU（2026-12-03 用户口径）。

  7 件  → 7SetA                      $29.99
  10 件 → 10SetA / 10SetB / 10SetC    $35.99  （三色合一个 SPU，多复色）
  12 件 → 12SetA / 12SetB             $35.99  （两色合一个 SPU）
  14 件 → 14SetA                      $40.99

类目 31910「女士休闲运动背心」是**单件类目**，没有件数属性 ——
件数只体现在货号与图片（每张色卡上印着 7/10/12/14 PACK）。

尺码口径（用户 2026-12-03 截图）：衣长 63/65/67/69/71、胸围 96/100/104/110/116、
袖长 16/17/18/19/20；**胸围不乘 2**。复用已有私有模板 202301。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(r"D:\AI-workplace\TEMU")
OUT = ROOT / "out" / "202301-spu"

CAT_ID = 31909                    # 运动与户外用品>健身、训练用品>健身服>女士>女士休闲运动衫T恤>女士休闲运动T恤
#: 必须用**商品私有**模板（reusable=false）才渲染。
#: 同名的 `17595938497252`（name=202301, reusable=true）是公共模板，
#: 挂上去 save 会成功、但后台一直显示「未添加 | 添加尺码表」（2026-12-03 实测）。
SIZE_TPL = 17595938694909          # name=202301-private，classId=5，数值与工厂表一致

SIZE_VALUES = {
    "S":   {"衣长": 63, "胸围": 96,  "袖长": 16},
    "M":   {"衣长": 65, "胸围": 100, "袖长": 17},
    "L":   {"衣长": 67, "胸围": 104, "袖长": 18},
    "XL":  {"衣长": 69, "胸围": 110, "袖长": 19},
    "XXL": {"衣长": 71, "胸围": 116, "袖长": 20},
}

ATTRS = {
    "材质": "聚酯纤维(涤纶）",
    "成分": {"聚酯纤维(涤纶)Polyester": 100},
    "基布成分": "聚酯纤维(涤纶)Polyester",
    "风格": "运动",
    "护理说明": "可机洗且不可干洗",
    "领型": "圆领",
    "面料": "微弹",
    "是否透明": "否",
    "图案": "纯色",
    "季节": ["春/夏/秋"],
    "细节": "无",
    "印花类型": "无印花",
    "织造方式": "针织(含钩织、毛织面料)",
    "面料纹理1": "光面",
    "里料纹理": "无里料/无内衬",
    "面料克重1（g/m²)": "140",
    "袖长": "短袖",
    "袖型": "常规袖/直筒袖",
    "廓形": "常规",
    "长度": "常规款",
}

#: 件数 → (价格, [(货号后缀, 重量表)])
SPUS = {
    7: (29.99, [("7SetA", {"S": 420, "M": 450, "L": 480, "XL": 510, "XXL": 540})]),
    10: (35.99, [
        ("10SetA", {"S": 600, "M": 625, "L": 650, "XL": 675, "XXL": 700}),
        ("10SetB", {"S": 600, "M": 625, "L": 650, "XL": 675, "XXL": 700}),
        ("10SetC", {"S": 600, "M": 625, "L": 650, "XL": 675, "XXL": 700}),
    ]),
    12: (35.99, [
        ("12SetA", {"S": 720, "M": 750, "L": 780, "XL": 810, "XXL": 840}),
        ("12SetB", {"S": 720, "M": 750, "L": 780, "XL": 810, "XXL": 840}),
    ]),
    14: (40.99, [("14SetA", {"S": 840, "M": 875, "L": 910, "XL": 945, "XXL": 980})]),
}

#: 颜色必须用**该类目色表里的标准值**，否则 specId=0 → 后台不生成 SKU 行
#: （体积/重量/货号/申报价都没地方填）。
#: ⚠ 且 TEMU 规定**一个颜色只能一个 SKC**：同一 SPU 下的多复色必须各用不同的
#:   标准色值，否则后端静默合并、只剩一个 SKC（2026-12-03 实测）。
#:   类目 31909 没有「混合色」，故按各自色卡的主色取标准值
#:   （与 53539186922 那款六复色的做法一致）。
COLOR = "花色"          # 单 SKC 时用这个（多色混装语义最贴）

#: 多复色的货号 → 标准色名（按色卡主色）
COLOR_OF = {
    # 10 件套：A=黑灰蓝白红为主 → 黑色 / B=酒红白蓝灰黑 → 酒红色 / C=浅蓝绿粉灰黑 → 浅蓝色
    "10SetA": "黑色",
    "10SetB": "酒红色",
    "10SetC": "浅蓝色",
    # 12 件套：A=七加五(酒红黑灰蓝白粉卡其) → 多色 / B=七加浅蓝绿粉卡其黑 → 军绿色
    "12SetA": "花色",
    "12SetB": "军绿色",
    # 14 件套：七色x2
    "14SetA": "花色",
    "7SetA":  "花色",
}

TITLE_FMT = ("%d Pcs Womens Crew Neck Short Sleeve T Shirts Breathable Quick Dry "
             "Lightweight Casual Workout Yoga Active Tops")


def imgs_for(code: str) -> list[str]:
    d = OUT / code / "img"
    ps = sorted(d.glob("*.jpg"))
    if not ps:
        raise SystemExit("没有图片: %s（先跑 _prep_202301_spu.py）" % d)
    return [str(p).replace("\\", "/") for p in ps]


def one(suffix: str, price: float, weights: dict, pcs: int) -> dict:
    return {
        "cat_id": CAT_ID,
        "sites": ["美国站"],
        "warehouses": ["恒信加州3", "加州三仓"],
        "title": TITLE_FMT % pcs,
        "title_en": TITLE_FMT % pcs,
        "freight_template_id": "HFT-17641354508533933163",
        "shipment_limit_hours": 48,
        "origin": {"countryShortName": "CN", "region2Id": 43000000000006},
        "attributes": ATTRS,
        "size_profile": "top",
        "size_template_id": SIZE_TPL,
        "size_values": SIZE_VALUES,
        "ext_code": "BHY-202301-%s" % suffix,
        "color": COLOR_OF.get(suffix, COLOR),
        "images": imgs_for(suffix),
        "default_volume_cm": [30, 25, 4],
        "sizes": {
            sz: {
                "ext_code": "BHY-202301-%s-%s" % (suffix, sz),
                "price_usd": price,
                "weight_g": w,
                "stock": 0,
            } for sz, w in weights.items()
        },
    }


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    for pcs, (price, variants) in SPUS.items():
        title = TITLE_FMT % pcs
        if len(variants) == 1:
            suffix, weights = variants[0]
            sp = one(suffix, price, weights, pcs)
            sp["title"] = sp["title_en"] = title
            p = OUT / ("spec_202301-%s.json" % suffix)
            p.write_text(json.dumps(sp, ensure_ascii=False, indent=2), encoding="utf-8")
            print("%2d 件  %-22s $%.2f  图 %d 张  → %s"
                  % (pcs, sp["ext_code"], price, len(sp["images"]), p.name))
        else:
            sp = one(variants[0][0], price, variants[0][1], pcs)
            sp["title"] = sp["title_en"] = title
            sp.pop("ext_code", None)
            sp.pop("color", None)
            sp.pop("images", None)
            sp.pop("sizes", None)
            skcs = []
            for suffix, weights in variants:
                skcs.append({
                    "ext_code": "BHY-202301-%s" % suffix,
                    "color": COLOR_OF.get(suffix, COLOR),
                    "images": imgs_for(suffix),
                    "sizes": {
                        sz: {
                            "ext_code": "BHY-202301-%s-%s" % (suffix, sz),
                            "price_usd": price,
                            "weight_g": w,
                            "stock": 0,
                        } for sz, w in weights.items()
                    },
                })
            sp["skcs"] = skcs
            tag = "%dSet" % pcs
            p = OUT / ("spec_202301-%s.json" % tag)
            p.write_text(json.dumps(sp, ensure_ascii=False, indent=2), encoding="utf-8")
            print("%2d 件  %-22s $%.2f  %d 个复色  图 %s  → %s"
                  % (pcs, "BHY-202301-%s(A/B/C)" % tag, price, len(skcs),
                     "/".join(str(len(s["images"])) for s in skcs), p.name))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
