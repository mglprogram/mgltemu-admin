# -*- coding: utf-8 -*-
"""KLS 204605 女士抽绳阔腿运动长裤尺码表（私有模板）。

工厂表 TTSA-女士抽绳口袋直筒裤 (2026.3.14)：
  尺码        S     M     L     XL    XXL
  腰围-半围   33    35    37    39    41    → ×2 = 66/70/74/78/82
  臀围-半围   46    48    50    52    54    → ×2 = 92/96/100/104/108
  裤长(含腰带)99    100   101   102   103
  裤内长      72    72    72    72    72

用户 2026-12-17：腰围/臀围 ×2。

⚠ 现有公共模板 17595594491954（204605）XXL 腰围错填成 42（应 82），
  且公共模板挂草稿不渲染 ⇒ 必须新建私有修正版。
单测口径：该类目裤内长必填（沿用公共模板四字段），localSizeSource=1。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
import temu_publish_build as pb  # noqa: E402
from temu_publish_api import TemuSession  # noqa: E402

CAT_ID = 34610
PORT = 53027
TPL_NAME = "204605"
BONE = 17595594491954   # 公共 204605 作骨架

SIZES = ["S", "M", "L", "XL", "XXL"]
VALUES = {
    "裤长":     ["99", "100", "101", "102", "103"],
    "裤内长":   ["72", "72", "72", "72", "72"],
    "腰围全围": ["66", "70", "74", "78", "82"],     # 33/35/37/39/41 ×2
    "臀围全围": ["92", "96", "100", "104", "108"],  # 46/48/50/52/54 ×2
}
EID = {"裤长": 10008, "裤内长": 10009, "腰围全围": 10005, "臀围全围": 10006}


def main() -> int:
    s = TemuSession(PORT)
    base = s.post("/anniston-agent-seller/sizespec/query",
                  {"businessId": BONE, "reusable": True})
    vo = (base.get("result") or {}).get("sizeSpecDataVO") or {}
    if not vo:
        raise SystemExit("取不到骨架模板 204605")
    print("骨架:", vo.get("name"), "classId=", vo.get("classId"))

    content = vo.setdefault("contentVO", {})
    meta = content.setdefault("meta", {})
    id_of = {str(e.get("name")): int(e.get("id"))
             for e in (meta.get("elements") or [])}
    print("骨架元素:", id_of)
    for n in ("裤长", "裤内长", "腰围全围", "臀围全围"):
        if n in id_of:
            EID[n] = id_of[n]

    meta["elements"] = [{"id": EID[n], "name": n, "necessary": None,
                         "autoSelected": None, "unit": "cm"}
                        for n in ("裤长", "裤内长", "腰围全围", "臀围全围")]
    meta["groups"] = [{"id": 1, "name": "尺码", "supplierUnnecessary": None}]
    content["localSizeSource"] = 1

    records = []
    for i, size in enumerate(SIZES):
        vals = {"1": size}
        vlist = [{"id": 1, "value": size}]
        for n in ("裤长", "裤内长", "腰围全围", "臀围全围"):
            vals[str(EID[n])] = VALUES[n][i]
            vlist.append({"id": EID[n], "value": VALUES[n][i]})
        records.append({"values": vals, "valueList": vlist})
    content["records"] = records

    payload = pb.build_sizespec_payload(vo, new_name=TPL_NAME,
                                        cat_id=CAT_ID, reusable=False)
    payload["content"]["localSizeSource"] = 1
    out = Path(r"D:\AI-workplace\TEMU\out\temu-publish\sizespec_204605_kls.json")
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print("请求体:", out)
    for n in ("裤长", "裤内长", "腰围全围", "臀围全围"):
        print("  %-8s %s" % (n, VALUES[n]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
