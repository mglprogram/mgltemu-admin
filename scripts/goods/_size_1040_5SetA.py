# -*- coding: utf-8 -*-
"""BEL-1040-5SetA 男童新奇 T 恤私有尺码表（青少年 13Y/14Y/15Y/16Y）。

工厂尺码表（图四）：
  胸围全围 84/90/96/104/110（已是全围）
  衣长 66/69/72/75/77
  袖长 68/71/74/77/80
尺码映射：13Y=S, 14Y=M, 15Y=L, 16Y=XL（前 4 码），XXL 不落到类目可选青少年码，
故私有表只建 13Y/14Y/15Y/16Y 四行；后续如需 XXL 再补 17Y 等映射确认。
骨架：店铺公共模板 104504（classId=125）。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
import temu_publish_build as pb  # noqa: E402
from temu_publish_api import TemuSession  # noqa: E402

CAT_ID = 30279
PORT = 63095
TPL_NAME = "1040-5SetA"
BONE = 17595794349101

SIZES = ["13Y", "14Y", "15Y", "16Y"]
VALUES = {
    "衣长": ["66", "69", "72", "75"],
    "胸围全围": ["84", "90", "96", "104"],
    "袖长": ["68", "71", "74", "77"],
}
EID = {"衣长": 10003, "胸围全围": 10002, "袖长": 10004}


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

    cols = ("衣长", "胸围全围", "袖长")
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
    out = Path(r"D:\AI-workplace\TEMU\out\temu-publish\sizespec_1040_5SetA.json")
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print("请求体:", out)
    for n in cols:
        print("  %-8s %s" % (n, VALUES[n]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
