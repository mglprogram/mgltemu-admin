# -*- coding: utf-8 -*-
"""KLS 201701-1B / 201701-2B 收腹带私有尺码表（对齐 BEL 成功口径）。

工厂 201701 束腰-单腰带，前 5 码：
  尺码   腹围-拉链款(cm)  高度(cm)
  S      64               29
  M      68               30
  L      74               31
  XL     80               32
  XXL    84               33

⚠ createSizeSpec 不能带 catId（否则报 [高]必填），classId=80，
  元素：腰围全围(10005)=腹围、裤长(10008)=高度；reusable=False、localSizeSource=1。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
import temu_publish_build as pb  # noqa: E402

PORT = 61193
CLASS_ID = 80
SIZES = ["S", "M", "L", "XL", "XXL"]
VALUES = {
    "腰围全围": ["64", "68", "74", "80", "84"],  # 10005 = 腹围
    "裤长":     ["29", "30", "31", "32", "33"],  # 10008 = 高度
}
EID = {"腰围全围": 10005, "裤长": 10008}
TPLS = {"1B": "201701-1B", "2B": "201701-2B"}


def main() -> int:
    vo = {
        "name": "201701",
        "classId": CLASS_ID,
        "contentVO": {
            "generalSizeType": 1,
            "localSizeSource": 1,
            "meta": {
                "groups": [{"id": 1, "name": "尺码", "supplierUnnecessary": None}],
                "elements": [
                    {"id": EID[n], "name": n, "necessary": None,
                     "autoSelected": None, "unit": "cm"}
                    for n in ("腰围全围", "裤长")
                ],
            },
            "records": [],
        },
        "ext": {},
    }
    for i, size in enumerate(SIZES):
        vals = {"1": size}
        vlist = [{"id": 1, "value": size}]
        for n in ("腰围全围", "裤长"):
            vals[str(EID[n])] = VALUES[n][i]
            vlist.append({"id": EID[n], "value": VALUES[n][i]})
        vo["contentVO"]["records"].append({"values": vals, "valueList": vlist})

    out_dir = Path(r"D:\AI-workplace\TEMU\out\temu-publish")
    out_dir.mkdir(parents=True, exist_ok=True)
    for key, tpl_name in TPLS.items():
        payload = pb.build_sizespec_payload(vo, new_name=tpl_name,
                                            cat_id=None, reusable=False)
        payload.pop("catId", None)
        payload["classId"] = CLASS_ID
        payload["content"]["localSizeSource"] = 1
        out = out_dir / ("sizespec_%s_kls.json" % tpl_name)
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        print("请求体:", out, "name=", tpl_name, "classId=", CLASS_ID)
    for n in ("腰围全围", "裤长"):
        print("  %-8s %s" % (n, VALUES[n]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
