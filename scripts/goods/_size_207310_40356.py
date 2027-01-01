# -*- coding: utf-8 -*-
"""BHY 207310 女士家居服套装（40356）双私有尺码表：上衣 classId=5 + 下装 classId=6。

用户工厂图 TTSA运营10部-女士休闲运动套装-牛奶丝双面轻磨毛(6.1)：
  上衣：胸围-半围 41/43/46/49/52 → ×2 = 82/86/92/98/104
        衣长 51/52/53.5/55/56.5；袖长 60/61/62/63/64
  下装：腰围-半围 35/37/40/43/46 → ×2 = 70/74/80/86/92
        臀围-半围 49/52/55/58/62 → ×2 = 98/104/110/116/124
        裤长(含腰带) 102/103/104/105/106；裤内长 75
⚠ 公共 207310-下装 模板 XL 臀围误写 117，本脚本改为 116（截图 58×2）。
套装类目不允许单一 createSizeSpec，需两张表 → spec 用 size_template_ids=[上衣,下装]。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
import temu_publish_build as pb  # noqa: E402
from temu_publish_api import TemuSession  # noqa: E402

CAT_ID = 40356
PORT = 65001
BONE_TOP = 17595945901553      # 207310-上衣（classId=5，公共）
BONE_BOTTOM = 17595945899759   # 207310-下装（classId=6，公共）

TOP = {
    "S":   {"胸围全围": "82", "衣长": "51", "袖长": "60"},
    "M":   {"胸围全围": "86", "衣长": "52", "袖长": "61"},
    "L":   {"胸围全围": "92", "衣长": "53.5", "袖长": "62"},
    "XL":  {"胸围全围": "98", "衣长": "55", "袖长": "63"},
    "XXL": {"胸围全围": "104", "衣长": "56.5", "袖长": "64"},
}
BOTTOM = {
    "S":   {"腰围全围": "70", "臀围全围": "98",  "裤长": "102", "裤内长": "75"},
    "M":   {"腰围全围": "74", "臀围全围": "104", "裤长": "103", "裤内长": "75"},
    "L":   {"腰围全围": "80", "臀围全围": "110", "裤长": "104", "裤内长": "75"},
    "XL":  {"腰围全围": "86", "臀围全围": "116", "裤长": "105", "裤内长": "75"},
    "XXL": {"腰围全围": "92", "臀围全围": "124", "裤长": "106", "裤内长": "75"},
}


def build_one(s, bone, name, values, outname):
    r = s.post("/anniston-agent-seller/sizespec/query", {"businessId": bone, "reusable": True})
    vo = (r.get("result") or {}).get("sizeSpecDataVO") or {}
    if not vo:
        raise SystemExit("取不到骨架 %s" % bone)
    c = vo.setdefault("contentVO", {})
    meta = c.setdefault("meta", {})
    id_of = {str(e.get("name")): int(e.get("id")) for e in (meta.get("elements") or [])}
    print(" 骨架", vo.get("name"), "classId=", vo.get("classId"), id_of)
    # 改值
    for size, vals in values.items():
        for nm, v in vals.items():
            ok = pb.set_size_value(vo, size, id_of[nm], v)
            if not ok:
                print("   !! set fail", size, nm)
    c["localSizeSource"] = 1
    # ⚠ 40356 套装类目带 catId 会报「尺码参数[胸围全围, 衣长, 袖长]暂不支持」，
    #   实测 cat_id=None 才建得出私有表（已建：上衣 17596012252194 / 下装 17596012251487）。
    #   重跑会再造一条，勿重复执行。
    payload = pb.build_sizespec_payload(vo, new_name=name, cat_id=None, reusable=False)
    payload["content"]["localSizeSource"] = 1
    pf = Path(r"D:\AI-workplace\TEMU\out\temu-publish\%s" % outname)
    pf.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    nid = s.sizespec_create(payload)
    print("  新建私有尺码表:", nid, "name=", name, "payload:", pf)
    return nid


def main():
    s = TemuSession(PORT)
    top_id = build_one(s, BONE_TOP, "207310-上衣", TOP, "sizespec_207310_top_40356.json")
    bot_id = build_one(s, BONE_BOTTOM, "207310-下装", BOTTOM, "sizespec_207310_bottom_40356.json")
    print("IDs:", top_id, bot_id)

    # 回读
    for bid in (top_id, bot_id):
        r = s.post("/anniston-agent-seller/sizespec/query", {"businessId": bid, "reusable": False})
        vo = (r.get("result") or {}).get("sizeSpecDataVO") or {}
        c = vo.get("contentVO") or {}
        id2n = {str(e["id"]): e["name"] for e in ((c.get("meta") or {}).get("elements") or [])}
        print("回读", bid, vo.get("name"), "classId=", vo.get("classId"))
        for rec in (c.get("records") or []):
            v = rec.get("values") or {}
            print("   ", v.get("1"), {id2n.get(k, k): x for k, x in v.items() if k != "1"})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
