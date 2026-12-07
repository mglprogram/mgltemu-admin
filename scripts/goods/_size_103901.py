# -*- coding: utf-8 -*-
"""103901 男士压缩保暖上衣尺码表（私有）。

工厂表（US-T-103901，10.7 修正）：
  尺寸       S    M    L    XL   2XL
  衣长       66   69   72   75   78
  胸围-腋下  46   49   52   55   58     → ×2 = 92/98/104/110/116
  肩宽+袖长  67   70   73   75   78     → 用户指定此为「袖长」

用户 2026-12-07：
  · 胸围 ×2
  · 袖长填 67/70/73/75/78（「肩宽+袖长」行）
  · 上衣口径：衣长/胸围全围/袖长
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
import temu_publish_build as pb  # noqa: E402
from temu_publish_api import TemuSession  # noqa: E402

CAT_ID = 34960
PORT = 57581
TPL_NAME = "103901"
BONE = 17595590915515   # 103903-上（公共）作骨架

SIZES = ["S", "M", "L", "XL", "XXL"]   # 类目标准码是 XXL，不是 2XL
VALUES = {
    "衣长":     ["66", "69", "72", "75", "78"],
    "胸围全围": ["92", "98", "104", "110", "116"],   # 腋下 46/49/52/55/58 ×2
    "袖长":     ["67", "70", "73", "75", "78"],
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
    # 沿用骨架的实际元素 id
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
    out = Path(r"D:\AI-workplace\TEMU\out\temu-publish\sizespec_103901.json")
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print("请求体:", out)
    for n in ("衣长", "胸围全围", "袖长"):
        print("  %-8s %s" % (n, VALUES[n]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
