# -*- coding: utf-8 -*-
"""BHY 102105-3BHL / 3BGR 男童新奇帽衫私有尺码表（类目 30288，端口 60924）。

沿用 102105 历史工厂表（见 _spec_102105_kls.py 的 SIZE_VALUES）：
  尺码   衣长    胸围全围  袖长
  S      71      100      77.5
  M      72.5    108      79
  L      74      116      80.5
  XL     75.5    126      82
图库中 3BHL / 3BGR 未见专属尺码表；类目 30288 尺码可选值包含 13Y/14Y/15Y/16Y，
按用户口径映射 13Y=S, 14Y=M, 15Y=L, 16Y=XL，只保留 4 码（取消 XXL）。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
from temu_publish_api import TemuSession  # noqa: E402

CAT_ID = 30288
PORT = 60924
TPL_NAME = "102105-3B"

# 类目 30288 实际可选青少年尺码值（4 码）
SIZES = ["13Y", "14Y", "15Y", "16Y"]
VALUES = {
    "衣长":     ["71", "72.5", "74", "75.5"],
    "胸围全围": ["100", "108", "116", "126"],
    "袖长":     ["77.5", "79", "80.5", "82"],
}
EID = {"衣长": 10003, "胸围全围": 10002, "袖长": 10004}


def main() -> int:
    s = TemuSession(PORT)
    base = s.post("/anniston-agent-seller/sizespec/query",
                  {"businessId": 17595938694909, "reusable": False})
    vo = (base.get("result") or {}).get("sizeSpecDataVO") or {}
    if not vo:
        raise SystemExit("取不到骨架模板")
    print("骨架:", vo.get("name"), "classId=", vo.get("classId"))

    content = vo.setdefault("contentVO", {})
    meta = content.setdefault("meta", {})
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

    payload = {
        "content": {
            "localSizeSource": 1,
            "generalSizeType": 1,
            "meta": {"elements": meta["elements"], "groups": meta["groups"]},
            "records": [{"values": r["values"]} for r in records],
        },
        "catId": CAT_ID,
        "classId": vo.get("classId"),
        "name": TPL_NAME,
        "reusable": False,
        "ext": {
            "manualGroupIdList": [],
            "isDoubleSize": False,
            "unEnbleAutoSelectedList": [10001, 10002, 10003, 10004, 10005, 10024, 10026],
        },
        "productCreateTime": None,
    }
    out = Path(r"D:\AI-workplace\TEMU\out\temu-publish\sizespec_102105-3b-4size.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print("请求体:", out)
    for n in ("衣长", "胸围全围", "袖长"):
        print("  %-8s %s" % (n, VALUES[n]))
    print("  尺码:", SIZES)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
