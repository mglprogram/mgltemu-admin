# -*- coding: utf-8 -*-
"""BHY 102204 男士速干短袖尺码表（私有模板）。

工厂表（102204 男士速干短袖 10.31 修改）：
  尺码       S     M     L     XL    2XL
  衣长       71    72.5  74    76.5  78
  胸围-腋下2CM 50   54    58    63    67    → ×2 = 100/108/116/126/134
  袖长       19.5  20.5  21.5  22.5  23.5

用户口径：上衣只填 衣长 / 胸围全围 / 袖长；胸围 ×2。
类目 34925 男士运动休闲 T 恤（BHY 店，端口 60924）。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
import temu_publish_build as pb  # noqa: E402
from temu_publish_api import TemuSession  # noqa: E402

CAT_ID = 34925
PORT = 60924
TPL_NAME = "102204"
BONE = 17595907460739   # 104504 公共模板（classId=3）

SIZES = ["S", "M", "L", "XL", "XXL"]
VALUES = {
    "衣长":     ["71", "72.5", "74", "76.5", "78"],
    "胸围全围": ["100", "108", "116", "126", "134"],   # 腋下 50/54/58/63/67 ×2
    "袖长":     ["19.5", "20.5", "21.5", "22.5", "23.5"],
}
EID = {"衣长": 10003, "胸围全围": 10002, "袖长": 10004}


def main() -> int:
    s = TemuSession(PORT)
    base = s.post("/anniston-agent-seller/sizespec/query",
                  {"businessId": BONE, "reusable": True})
    vo = (base.get("result") or {}).get("sizeSpecDataVO") or {}
    if not vo:
        raise SystemExit("取不到骨架模板")
    print("骨架:", vo.get("name"), "classId=", vo.get("classId"))

    content = vo.setdefault("contentVO", {})
    meta = content.setdefault("meta", {})
    id_of = {str(e.get("name")): int(e.get("id"))
             for e in (meta.get("elements") or [])}
    print("骨架元素:", id_of)
    for n in ("衣长", "胸围全围", "袖长"):
        if n in id_of:
            EID[n] = id_of[n]

    meta["elements"] = [{"id": EID[n], "name": n, "necessary": None,
                         "autoSelected": None, "unit": "cm"}
                        for n in ("衣长", "胸围全围", "袖长")]
    meta["groups"] = [{"id": 1, "name": "尺码", "supplierUnnecessary": None}]
    content["localSizeSource"] = 1

    records = []
    for i, size in enumerate(SIZES):
        vals = {"1": size}
        vlist = [{"id": 1, "value": size}]
        for n in ("衣长", "胸围全围", "袖长"):
            vals[str(EID[n])] = VALUES[n][i]
            vlist.append({"id": EID[n], "value": VALUES[n][i]})
        records.append({"values": vals, "valueList": vlist})
    content["records"] = records

    payload = pb.build_sizespec_payload(vo, new_name=TPL_NAME,
                                        cat_id=CAT_ID, reusable=False)
    payload["content"]["localSizeSource"] = 1
    out = Path(r"D:\AI-workplace\TEMU\out\temu-publish\sizespec_102204.json")
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print("请求体:", out)
    for n in ("衣长", "胸围全围", "袖长"):
        print("  %-8s %s" % (n, VALUES[n]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
