# -*- coding: utf-8 -*-
"""BEL-102104A-3GHL 男童新奇帽衫私有尺码表（青少年 13Y/14Y/15Y/16Y）。

工厂尺码表（图一）：
  肩宽 43/46/49/52/55（上衣口径不填肩宽）
  胸围全围 100/108/116/126/134（已是全围）
  袖长 19.5/20.5/21.5/22.5/23.5
  衣长未提供 → 留空（不臆造）

尺码映射：13Y=S, 14Y=M, 15Y=L, 16Y=XL（类目标准可选值）。
骨架：店铺公共模板 104504（classId=125，13-14Y/14Y/15Y/15-16Y/16Y）。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
import temu_publish_build as pb  # noqa: E402
from temu_publish_api import TemuSession  # noqa: E402

CAT_ID = 30288
PORT = 63095
TPL_NAME = "102104A-3GHL"
BONE = 17595794349101

SIZES = ["13Y", "14Y", "15Y", "16Y"]
VALUES = {
    "胸围全围": ["100", "108", "116", "126"],
    "袖长": ["19.5", "20.5", "21.5", "22.5"],
}
EID = {"胸围全围": 10002, "袖长": 10004, "衣长": 10003}


def main() -> int:
    s = TemuSession(PORT)
    base = s.post("/anniston-agent-seller/sizespec/query",
                  {"businessId": BONE, "reusable": True})
    vo = (base.get("result") or {}).get("sizeSpecDataVO") or {}
    if not vo:
        raise SystemExit("取不到骨架模板 104504")
    print("骨架:", vo.get("name"), "classId=", vo.get("classId"))

    content = vo.setdefault("contentVO", {})
    meta = content.setdefault("meta", {})
    id_of = {str(e.get("name")): int(e.get("id"))
             for e in (meta.get("elements") or [])}
    print("骨架元素:", id_of)
    for n in EID:
        if n in id_of:
            EID[n] = id_of[n]

    cols = ("胸围全围", "袖长")
    meta["elements"] = [{"id": EID[n], "name": n, "necessary": None,
                         "autoSelected": None, "unit": "cm"} for n in cols]
    meta["groups"] = [{"id": 1, "name": "尺码", "supplierUnnecessary": None}]
    content["localSizeSource"] = 1

    records = []
    for i, size in enumerate(SIZES):
        vals = {"1": size}
        vlist = [{"id": 1, "value": size}]
        for n in cols:
            vals[str(EID[n])] = VALUES[n][i]
            vlist.append({"id": EID[n], "value": VALUES[n][i]})
        records.append({"values": vals, "valueList": vlist})
    content["records"] = records

    payload = pb.build_sizespec_payload(vo, new_name=TPL_NAME,
                                        cat_id=CAT_ID, reusable=False)
    payload["content"]["localSizeSource"] = 1
    out = Path(r"D:\AI-workplace\TEMU\out\temu-publish\sizespec_102104A_3GHL.json")
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print("请求体:", out)
    for n in cols:
        print("  %-8s %s" % (n, VALUES[n]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
