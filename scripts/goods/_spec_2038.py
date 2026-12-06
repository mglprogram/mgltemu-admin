# -*- coding: utf-8 -*-
"""2038 孕妇瑜伽长裤 8 件套 spec。

  BHY-2038-8SetA  $40.99

类目 29434 孕妇运动裤。
尺码：复用公共模板 2038（17595255699276）——数值与工厂表完全一致：
      腰围全围 66/70/74/78/82（上腰围×2）、臀围全围 80/84/88/92/96、
      裤长 95/96/97/98/99、裤内长 66/66.5/67/67.5/68
      ⚠ 该类目自建私有模板报错（裤内长必填 + 录入报错），只能复用公共模板。

重量：700/740/780/820/860（用户 2026-12-05）。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

OUT = Path(r"D:\AI-workplace\TEMU\out\2038-8SetA")

CAT_ID = 29434
#: ⚠ 必须用**私有**模板才渲染（公共模板挂草稿后页面一直显示「未添加」）。
#: 该类目自建要点：
#:   · 裤内长是必填项，不能省
#:   · content.localSizeSource 必须是 1（=系统录入）；
#:     改成 2 是「手动录入」，会报「必须填写基码表信息」
SIZE_TPL = 17595959154276      # 私有模板 2038

#: 三个复色 → 标准色值
#: ⚠ 一个颜色只能一个 SKC：多复色必须各用**不同标准色**，
#:   自定义色 specId=0 会导致后台不生成 SKU 行（报 Product SKU List cannot be empty）。
SKCS = {
    "8SetA": "混合色",
    "8SetB": "酒红色",      # 8SetB 色卡是枣红改粉系
    "8SetC": "深灰色",      # 8SetC 无专属色卡，取中性深灰
}
COLOR = "混合色"
PRICE = 40.99
WEIGHTS = {"S": 700, "M": 740, "L": 780, "XL": 820, "XXL": 860}

SIZE_VALUES = {
    "S":   {"裤长": 95, "腰围": 66, "臀围": 80},
    "M":   {"裤长": 96, "腰围": 70, "臀围": 84},
    "L":   {"裤长": 97, "腰围": 74, "臀围": 88},
    "XL":  {"裤长": 98, "腰围": 78, "臀围": 92},
    "XXL": {"裤长": 99, "腰围": 82, "臀围": 96},
}

ATTRS = {
    "材质": "聚酯纤维(涤纶）",
    "成分": {"聚酯纤维(涤纶）": 80, "氨纶（Elastane）": 20},
    "里衬成分": "聚酯纤维(涤纶）",
    "季节": ["春", "秋", "冬"],
    "风格": "运动",
    "护理说明": "可机洗且不可干洗",
    "类型": "运动裤",
    "图案": "纯色",
    "是否透明": "否",
    "面料": "高弹",
    "细节": "无",
    "印花类型": "无印花",
    "织造方式": "针织(含钩织、毛织面料)",
    "面料纹理1": "光面",
    "里料纹理": "无里料/无内衬",
    "面料克重1（g/m²)": "220",
    "里料克重（g/m²)": "220",
    "腰线": "高腰",
    "版型": "紧身",
    "廓形": "紧身",
    "长度": "九分",
    "适用人群": "孕产妇",
    "场景": ["瑜伽", "休闲"],
}

TITLE = ("8 Pcs Maternity Leggings Over the Belly Pregnancy Yoga Pants "
         "Stretchy Workout Activewear with Pockets")


def imgs_for(code: str) -> list[str]:
    """code 为空 → 8SetA 的 img/；否则 img/<code>/img/"""
    d = (OUT / "img") if not code else (OUT / code / "img")
    ps = sorted(d.glob("*.jpg"))
    if not ps:
        raise SystemExit("没有图片: %s" % d)
    return [str(p).replace("\\", "/") for p in ps]


def main() -> int:
    skcs = []
    for code, color in SKCS.items():
        skcs.append({
            "ext_code": "BHY-2038-%s" % code,
            "color": color,
            "images": imgs_for("" if code == "8SetA" else code),
            "sizes": {
                sz: {
                    "ext_code": "BHY-2038-%s-%s" % (code, sz),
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
        "size_profile": "pants",
        "size_template_id": SIZE_TPL,
        "size_values": SIZE_VALUES,
        "skcs": skcs,
        "default_volume_cm": [30, 25, 5],
    }
    p = OUT / "spec_2038-8SetA.json"
    p.write_text(json.dumps(sp, ensure_ascii=False, indent=2), encoding="utf-8")
    print("写出:", p)
    print("  尺码表 %s | $%.2f" % (SIZE_TPL, PRICE))
    for s in skcs:
        print("  %-22s %-6s 图 %d 张" % (s["ext_code"], s["color"], len(s["images"])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
