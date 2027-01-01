# -*- coding: utf-8 -*-
"""给 BEL / KLS 店铺各建 207310 的双私有尺码表（上衣 classId=5 + 下装 classId=6）。

口径同 BHY：40356 套装类目带 catId 会报「尺码参数暂不支持」，cat_id=None 可建。
数值：上衣 胸围全围 82/86/92/98/104、衣长 51/52/53.5/55/56.5、袖长 60/61/62/63/64
      下装 腰围 70/74/80/86/92、臀围 98/104/110/116/124、裤长 102-106、裤内长 75
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
import temu_publish_build as pb  # noqa: E402
from temu_publish_api import TemuSession  # noqa: E402

STORE_PORTS = {"BEL": 64155, "KLS": 61193}
# 各店自己的骨架（BHY 的模板 ID 在 BEL/KLS 不存在）
BONES = {
    "BEL": (17595870628474, 17595870632555),   # BEL 207310-top / 207310-pant
    "KLS": (17595122633122, 17595594491954),   # KLS 202304(classId5,3元素) / 204605(classId6,4元素)
}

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


def build_one(s, bone, name, values):
    r = s.post("/anniston-agent-seller/sizespec/query", {"businessId": bone, "reusable": True})
    vo = (r.get("result") or {}).get("sizeSpecDataVO") or {}
    if not vo:
        raise SystemExit("取不到骨架 %s" % bone)
    c = vo.setdefault("contentVO", {})
    meta = c.setdefault("meta", {})
    id_of = {str(e.get("name")): int(e.get("id")) for e in (meta.get("elements") or [])}
    for size, vals in values.items():
        for nm, v in vals.items():
            if not pb.set_size_value(vo, size, id_of[nm], v):
                print("   !! set fail", size, nm)
    c["localSizeSource"] = 1
    payload = pb.build_sizespec_payload(vo, new_name=name, cat_id=None, reusable=False)
    payload["content"]["localSizeSource"] = 1
    nid = s.sizespec_create(payload)
    print("   新建:", nid, name, "classId=", vo.get("classId"))
    return nid


def main():
    out = {}
    for store, port in STORE_PORTS.items():
        print("===", store, port)
        s = TemuSession(port)
        bt, bb = BONES[store]
        t = build_one(s, bt, "207310-上衣", TOP)
        b = build_one(s, bb, "207310-下装", BOTTOM)
        # 回读校验
        for bid, exp in ((t, TOP), (b, BOTTOM)):
            rr = s.post("/anniston-agent-seller/sizespec/query", {"businessId": bid, "reusable": False})
            v = (rr.get("result") or {}).get("sizeSpecDataVO") or {}
            cc = v.get("contentVO") or {}
            id2n = {str(e["id"]): e["name"] for e in ((cc.get("meta") or {}).get("elements") or [])}
            print("   回读", bid, v.get("name"), "classId=", v.get("classId"))
            for rec in (cc.get("records") or []):
                vv = rec.get("values") or {}
                print("      ", vv.get("1"), {id2n.get(k, k): x for k, x in vv.items() if k != "1"})
        out[store] = [t, b]
    print("IDS:", json.dumps(out))
    Path(r"D:\AI-workplace\TEMU\out\temu-publish\sizespec_207310_bel_kls_ids.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
