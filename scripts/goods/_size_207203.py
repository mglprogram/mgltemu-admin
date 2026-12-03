# -*- coding: utf-8 -*-
"""207203 尺码表：S/M/L/XL/XXL 五码，建私有模板。

工厂表（2024/12/2 版，女士紧身短袖-短款到髂骨）：
  尺寸        S     M     L     XL    2XL
  衣长        52    53    54    56    57
  肩宽        37    38    39    40    41
  胸围-半围   41    43    46    49    52
  腰围-半围   36    38    41    44    47
  脚围-半围   37    39    42    45    48
  领宽        16.5  17    17.5  18    18.5
  领深        8.25  8.5   8.75  9     9.25
  袖长        16    16.5  17    17.5  18
  袖口宽      13    13.5  14    14.5  15

⚠ 用户 2026-12-03 确认：表里标的是**半围**，TEMU 的「胸围全围」要全围
   ⇒ 胸围 ×2 = 82 / 86 / 92 / 98 / 104。

口径（沿用 2026-11-26 定）：上衣只填 衣长 / 胸围全围 / 袖长。
2XL 为工厂表最后一列，映射到 TEMU 的 XXL（类目标准尺码只到 XXL）。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
import temu_publish_build as pb  # noqa: E402
from temu_publish_api import TemuSession  # noqa: E402

CAT_ID = 31909
PORT = 59582
TPL_NAME = "207203"

SIZES = ["S", "M", "L", "XL", "XXL"]
VALUES = {
    "衣长":     ["52", "53", "54", "56", "57"],
    "胸围全围": ["82", "86", "92", "98", "104"],    # 半围 41/43/46/49/52 × 2
    "袖长":     ["16", "16.5", "17", "17.5", "18"],
}

EID = {"衣长": 10003, "胸围全围": 10002, "袖长": 10004}


def main() -> int:
    sess = TemuSession(PORT)
    base = sess.post("/anniston-agent-seller/sizespec/query",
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

    records = []
    for i, size in enumerate(SIZES):
        vals = {"1": size}
        vlist = [{"id": 1, "value": size}]
        for name, eid in (("衣长", EID["衣长"]), ("胸围全围", EID["胸围全围"]),
                          ("袖长", EID["袖长"])):
            v = VALUES[name][i]
            vals[str(eid)] = v
            vlist.append({"id": eid, "value": v})
        records.append({"values": vals, "valueList": vlist})
    content["records"] = records

    payload = pb.build_sizespec_payload(vo, new_name=TPL_NAME,
                                        cat_id=CAT_ID, reusable=False)
    out = Path(r"D:\AI-workplace\TEMU\out\temu-publish\sizespec_207203.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print("请求体:", out)
    for name in ("衣长", "胸围全围", "袖长"):
        print("  %-8s %s" % (name, VALUES[name]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
