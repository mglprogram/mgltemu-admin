# -*- coding: utf-8 -*-
"""BHY YOGA 女士运动裙裤尺码表（私有模板）。

工厂表（用户截图 商品尺码表，腰围全围/裙长/裤长）：
  尺码    腰围全围  裙长  裤长
  S       62        25    86
  M       66        25    87.5
  L       70        25    89
  XL      76        25    90.5
  XXL     82        25    92

与现有公共模板 YOGA（17595536533990，classId=28）完全一致。
⚠ 公共模板挂草稿不渲染，必须建私有版。
类目 29051 女士运动裙裤（BHY，端口 60924）。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
import temu_publish_build as pb  # noqa: E402
from temu_publish_api import TemuSession  # noqa: E402

CAT_ID = 29051
PORT = 60924
TPL_NAME = "YOGA"
BONE = 17595536533990   # 公共 YOGA 作骨架（classId=28）

SIZES = ["S", "M", "L", "XL", "XXL"]
VALUES = {
    "腰围全围": ["62", "66", "70", "76", "82"],
    "裙长":     ["25", "25", "25", "25", "25"],
    "裤长":     ["86", "87.5", "89", "90.5", "92"],
}
EID = {"腰围全围": 10005, "裙长": 10011, "裤长": 10008}


def main() -> int:
    s = TemuSession(PORT)
    base = s.post("/anniston-agent-seller/sizespec/query",
                  {"businessId": BONE, "reusable": True})
    vo = (base.get("result") or {}).get("sizeSpecDataVO") or {}
    if not vo:
        raise SystemExit("取不到骨架模板 YOGA")
    print("骨架:", vo.get("name"), "classId=", vo.get("classId"))

    content = vo.setdefault("contentVO", {})
    meta = content.setdefault("meta", {})
    id_of = {str(e.get("name")): int(e.get("id"))
             for e in (meta.get("elements") or [])}
    print("骨架元素:", id_of)
    for n in ("腰围全围", "裙长", "裤长"):
        if n in id_of:
            EID[n] = id_of[n]

    meta["elements"] = [{"id": EID[n], "name": n, "necessary": None,
                         "autoSelected": None, "unit": "cm"}
                        for n in ("腰围全围", "裙长", "裤长")]
    meta["groups"] = [{"id": 1, "name": "尺码", "supplierUnnecessary": None}]
    content["localSizeSource"] = 1

    records = []
    for i, size in enumerate(SIZES):
        vals = {"1": size}
        vlist = [{"id": 1, "value": size}]
        for n in ("腰围全围", "裙长", "裤长"):
            vals[str(EID[n])] = VALUES[n][i]
            vlist.append({"id": EID[n], "value": VALUES[n][i]})
        records.append({"values": vals, "valueList": vlist})
    content["records"] = records

    payload = pb.build_sizespec_payload(vo, new_name=TPL_NAME,
                                        cat_id=CAT_ID, reusable=False)
    payload["content"]["localSizeSource"] = 1
    out = Path(r"D:\AI-workplace\TEMU\out\temu-publish\sizespec_YOGA.json")
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print("请求体:", out)
    for n in ("腰围全围", "裙长", "裤长"):
        print("  %-8s %s" % (n, VALUES[n]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
