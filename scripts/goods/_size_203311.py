# -*- coding: utf-8 -*-
"""203311 孕妇运动短袖 8 件套尺码表（私有）。

工厂表（203311-孕妇运动短袖-牛奶丝双面轻磨毛）：
  尺寸        S     M     L     XL    XXL
  衣长        66    67    69    70.5  72
  胸围-半围   43    45    49    52    55      → ×2
  袖长        18    18.5  19.5  20    21

用户口径：上衣只填 衣长/胸围全围/袖长。
  ⚠ 覆盆子表给出的胸围是**半围**，TEMU 要全围 ⇒ ×2 = 86/90/98/104/110

已有「203311」公共模板数值不对（衣长 66/67/68/69/70、胸围 86/90/94/98/102），
且公共模板挂草稿不渲染 ⇒ 必须按工厂表新建私有版。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
import temu_publish_build as pb  # noqa: E402
from temu_publish_api import TemuSession  # noqa: E402

CAT_ID = 29426
PORT = 51309
TPL_NAME = "203311"

SIZES = ["S", "M", "L", "XL", "XXL"]
VALUES = {
    "衣长":     ["66", "67", "69", "70.5", "72"],
    "胸围全围": ["86", "90", "98", "104", "110"],   # 半围 43/45/49/52/55 × 2
    "袖长":     ["18", "18.5", "19.5", "20", "21"],
}
EID = {"衣长": 10003, "胸围全围": 10002, "袖长": 10004}


def main() -> int:
    s = TemuSession(PORT)
    base = s.post("/anniston-agent-seller/sizespec/query",
                  {"businessId": 17595496884937, "reusable": True})
    vo = (base.get("result") or {}).get("sizeSpecDataVO") or {}
    if not vo:
        raise SystemExit("取不到骨架模板 203311")
    print("骨架:", vo.get("name"), "classId=", vo.get("classId"))

    content = vo.setdefault("contentVO", {})
    meta = content.setdefault("meta", {})
    # 量体项 ID 沿用骨架里的实际 id（避免硬编码错位）
    id_of = {str(e.get("name")): int(e.get("id"))
             for e in (meta.get("elements") or [])}
    print("骨架量体项:", id_of)
    for n in ("衣长", "胸围全围", "袖长"):
        if n in id_of:
            EID[n] = id_of[n]

    meta["elements"] = [{"id": EID[n], "name": n, "necessary": None,
                         "autoSelected": None, "unit": "cm"}
                        for n in ("衣长", "胸围全围", "袖长")]
    meta["groups"] = [{"id": 1, "name": "尺码", "supplierUnnecessary": None}]
    # localSizeSource 必须 1（系统录入）；2 是手动录入会报「必须填写基码表信息」
    content["localSizeSource"] = 1

    records = []
    for i, size in enumerate(SIZES):
        vals = {"1": size}
        vlist = [{"id": 1, "value": size}]
        for name in ("衣长", "胸围全围", "袖长"):
            v = VALUES[name][i]
            vals[str(EID[name])] = v
            vlist.append({"id": EID[name], "value": v})
        records.append({"values": vals, "valueList": vlist})
    content["records"] = records

    payload = pb.build_sizespec_payload(vo, new_name=TPL_NAME,
                                        cat_id=CAT_ID, reusable=False)
    payload["content"]["localSizeSource"] = 1
    out = Path(r"D:\AI-workplace\TEMU\out\temu-publish\sizespec_203311.json")
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print("请求体:", out)
    for n in ("衣长", "胸围全围", "袖长"):
        print("  %-8s %s" % (n, VALUES[n]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
