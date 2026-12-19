# -*- coding: utf-8 -*-
"""BHY 1042 男士紧身长短袖 10 件套尺码表（私有模板）。

工厂表（用户截图 商品尺码表 · 基础表）：
  尺码   胸围全围  衣长  袖长
  S      82        66    67
  M      88        69    70
  L      96        73    73
  XL     104       75    76
  XXL    110       78    79
  ⚠ 表中明确「胸围全围」，已是全围，不再 ×2。

类目 31899 男士运动上衣（BHY，端口 60924），与 1040 同类目。
骨架用公共 1040（classId=3）。公共模板挂草稿不渲染，必须私有版。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
import temu_publish_build as pb  # noqa: E402
from temu_publish_api import TemuSession  # noqa: E402

CAT_ID = 31899
PORT = 60924
TPL_NAME = "1042"
BONE = 17595558519693   # 公共 1040 作骨架

SIZES = ["S", "M", "L", "XL", "XXL"]
VALUES = {
    "衣长":     ["66", "69", "73", "75", "78"],
    "胸围全围": ["82", "88", "96", "104", "110"],   # 表中即全围，不×2
    "袖长":     ["67", "70", "73", "76", "79"],
}
EID = {"衣长": 10003, "胸围全围": 10002, "袖长": 10004}


def main() -> int:
    s = TemuSession(PORT)
    base = s.post("/anniston-agent-seller/sizespec/query",
                  {"businessId": BONE, "reusable": True})
    vo = (base.get("result") or {}).get("sizeSpecDataVO") or {}
    if not vo:
        raise SystemExit("取不到骨架模板 1040")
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
    out = Path(r"D:\AI-workplace\TEMU\out\temu-publish\sizespec_1042.json")
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print("请求体:", out)
    for n in ("衣长", "胸围全围", "袖长"):
        print("  %-8s %s" % (n, VALUES[n]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
