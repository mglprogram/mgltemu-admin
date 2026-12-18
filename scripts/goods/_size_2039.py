# -*- coding: utf-8 -*-
"""BHY 2039 孕妇瑜伽短裤 8 件套尺码表（私有模板）。

工厂表（孕妇瑜伽裤 24.01.22）：
  尺码         S    M    L    XL   2XL
  1/2上腰围    33   35   37   39   41  → ×2 = 66/70/74/78/82
  臀围        42   44   46   48   50  → ×2 = 84/88/92/96/100
  裤内缝      14   15   16   17   17（模板按 14/15/16/17/18，最末一档 18）

用户 2026-12-18：腰围/臀围 ×2。
类目 39133 孕妇短裤（BHY，端口 60924）。
⚠ 公共模板 2039（17595452927074）挂草稿不渲染，必须建私有版。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
import temu_publish_build as pb  # noqa: E402
from temu_publish_api import TemuSession  # noqa: E402

CAT_ID = 39133
PORT = 60924
TPL_NAME = "2039"
BONE = 17595452927074   # 公共 2039 作骨架

SIZES = ["S", "M", "L", "XL", "XXL"]
VALUES = {
    "裤内长":   ["14", "15", "16", "17", "18"],
    "腰围全围": ["66", "70", "74", "78", "82"],
    "臀围全围": ["84", "88", "92", "96", "100"],
}
EID = {"裤内长": 10009, "腰围全围": 10005, "臀围全围": 10006}


def main() -> int:
    s = TemuSession(PORT)
    base = s.post("/anniston-agent-seller/sizespec/query",
                  {"businessId": BONE, "reusable": True})
    vo = (base.get("result") or {}).get("sizeSpecDataVO") or {}
    if not vo:
        raise SystemExit("取不到骨架模板 2039")
    print("骨架:", vo.get("name"), "classId=", vo.get("classId"))

    content = vo.setdefault("contentVO", {})
    meta = content.setdefault("meta", {})
    id_of = {str(e.get("name")): int(e.get("id"))
             for e in (meta.get("elements") or [])}
    print("骨架元素:", id_of)
    for n in ("裤内长", "腰围全围", "臀围全围"):
        if n in id_of:
            EID[n] = id_of[n]

    meta["elements"] = [{"id": EID[n], "name": n, "necessary": None,
                         "autoSelected": None, "unit": "cm"}
                        for n in ("裤内长", "腰围全围", "臀围全围")]
    meta["groups"] = [{"id": 1, "name": "尺码", "supplierUnnecessary": None}]
    content["localSizeSource"] = 1

    records = []
    for i, size in enumerate(SIZES):
        vals = {"1": size}
        vlist = [{"id": 1, "value": size}]
        for n in ("裤内长", "腰围全围", "臀围全围"):
            vals[str(EID[n])] = VALUES[n][i]
            vlist.append({"id": EID[n], "value": VALUES[n][i]})
        records.append({"values": vals, "valueList": vlist})
    content["records"] = records

    payload = pb.build_sizespec_payload(vo, new_name=TPL_NAME,
                                        cat_id=CAT_ID, reusable=False)
    payload["content"]["localSizeSource"] = 1
    out = Path(r"D:\AI-workplace\TEMU\out\temu-publish\sizespec_2039.json")
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print("请求体:", out)
    for n in ("裤内长", "腰围全围", "臀围全围"):
        print("  %-8s %s" % (n, VALUES[n]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
