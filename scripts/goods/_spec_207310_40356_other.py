# -*- coding: utf-8 -*-
"""207310 扩展：BEL 4件套（用 BHY 版主图）+ KLS 六件套（3BHC + 6 新色号）。"""
import copy
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

OUT = Path(r"D:\AI-workplace\TEMU\out\207310-40356")

BEL_TPL = [17596012850241, 17596012851219]   # BEL 上衣/下装 私有
KLS_TPL = [17596012850248, 17596012849664]   # KLS 上衣/下装 私有

# ---------- BEL 4件套：复制 BHY 4pack 改前缀/仓库/尺码表 ----------
bhy4 = json.loads((OUT / "spec_BHY-207310-4pack.json").read_text(encoding="utf-8"))
bel4 = copy.deepcopy(bhy4)
bel4["warehouses"] = ["恒信加州3仓", "加州3仓"]
bel4["size_template_ids"] = BEL_TPL
for skc in bel4["skcs"]:
    skc["ext_code"] = skc["ext_code"].replace("BHY-", "BEL-", 1)
    for sz, cfg in skc["sizes"].items():
        cfg["ext_code"] = cfg["ext_code"].replace("BHY-", "BEL-", 1)
(OUT / "spec_BEL-207310-4pack.json").write_text(
    json.dumps(bel4, ensure_ascii=False, indent=2), encoding="utf-8")
print("写出 spec_BEL-207310-4pack.json SKC", len(bel4["skcs"]))

# ---------- KLS 六件套（7 SKC） ----------
bhy3 = json.loads((OUT / "spec_BHY-207310-3BHC.json").read_text(encoding="utf-8"))
COLORS = {
    "3BHC": "混合色",
    "2H1C": "浅灰色",
    "2H1B": "灰色",
    "2B1H": "黑色",
    "2B1C": "深灰色",
    "2C1H": "咖啡色",
    "2C1B": "深棕色",
}
WEIGHTS = {"S": 450, "M": 460, "L": 470, "XL": 480, "XXL": 490}
PRICE = 35.99

skcs = []
for code, color in COLORS.items():
    imgs = sorted((OUT / code / "img").glob("*.jpg"))
    if not imgs:
        raise SystemExit("缺图 %s" % code)
    skcs.append({
        "ext_code": "BK-207310-%s" % code,
        "color": color,
        "images": [str(p).replace("\\", "/") for p in imgs],
        "sizes": {
            sz: {
                "ext_code": "BK-207310-%s-%s" % (code, sz),
                "price_usd": PRICE,
                "weight_g": w,
                "stock": 0,
            } for sz, w in WEIGHTS.items()
        },
    })

kls = copy.deepcopy(bhy3)
kls["warehouses"] = ["恒信加州3", "加州3仓"]
kls["size_template_ids"] = KLS_TPL
kls["skcs"] = skcs
kls["title"] = ("Women's 3 Piece Lounge Sets Long Sleeve Top Wide Leg Pants "
                "Casual Solid Loungewear Outfits with Pockets")
kls["title_en"] = kls["title"]
(OUT / "spec_BK-207310-6set.json").write_text(
    json.dumps(kls, ensure_ascii=False, indent=2), encoding="utf-8")
print("写出 spec_BK-207310-6set.json SKC", len(skcs))
for s in skcs:
    print("   ", s["ext_code"], s["color"], len(s["images"]), "张")
print("KLS attrs 套装组成件数:", kls["attributes"].get("套装组成件数"), "| 成分:", kls["attributes"].get("成分"))
