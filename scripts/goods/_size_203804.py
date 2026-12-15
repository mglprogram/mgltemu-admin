# -*- coding: utf-8 -*-
"""203804 孕妇喇叭裤 8 件套尺码表（私有模板）。

工厂表 TTAA-孕妇喇叭裤-牛奶丝双面轻磨毛 (2025.11.10)：
  尺寸            S    M    L    XL   XXL
  1/2上腰围       33   35   37   39   41    → ×2 = 66/70/74/78/82
  臀围(裆部上5cm) 40   42   44   46   48    → ×2 = 80/84/88/92/96
  裤长(卷起来)    96   97   98   99   100
  裤内长          70   70.5 71   71.5 72
  大脚围(全围)    54   56   58   60   62
  膝盖(全围)      40   42   44   46   48
  喇叭口-宽度     32   33   34   35   36

⚠ 用户 2026-12-15 给了上腰围×2，其他数值表里已全围/全码。
口径（沿用 2026-11-26）：裤子只填 裤长 / 臀围 / 腰围。
但 29434 类目实测：**裤内长必填**（报「[裤内长]必填」），且 localSizeSource 必须=1。
所以 4 项都要填：裤长、裤内长、腰围全围、臀围全围。
裤内长 70/70.5/71/71.5/72 即工厂表原值。

⚠ 公共模板 203804（17595349100932）挂草稿不渲染，必须建私有版。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
import temu_publish_build as pb  # noqa: E402
from temu_publish_api import TemuSession  # noqa: E402

CAT_ID = 29434
PORT = 60924
TPL_NAME = "203804"
BONE = 17595349100932     # 公共 203804 作骨架

SIZES = ["S", "M", "L", "XL", "XXL"]
VALUES = {
    "裤长":     ["96", "97", "98", "99", "100"],
    "裤内长":   ["70", "70.5", "71", "71.5", "72"],
    "腰围全围": ["66", "70", "74", "78", "82"],     # 上腰围 33/35/37/39/41 ×2
    "臀围全围": ["80", "84", "88", "92", "96"],     # 臀围 40/42/44/46/48 ×2
}
EID = {"裤长": 10008, "裤内长": 10009, "腰围全围": 10005, "臀围全围": 10006}


def main() -> int:
    s = TemuSession(PORT)
    base = s.post("/anniston-agent-seller/sizespec/query",
                  {"businessId": BONE, "reusable": True})
    vo = (base.get("result") or {}).get("sizeSpecDataVO") or {}
    if not vo:
        raise SystemExit("取不到骨架模板 203804")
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
            v = VALUES[n][i]
            vals[str(EID[n])] = v
            vlist.append({"id": EID[n], "value": v})
        records.append({"values": vals, "valueList": vlist})
    content["records"] = records

    payload = pb.build_sizespec_payload(vo, new_name=TPL_NAME,
                                        cat_id=CAT_ID, reusable=False)
    payload["content"]["localSizeSource"] = 1
    out = Path(r"D:\AI-workplace\TEMU\out\temu-publish\sizespec_203804.json")
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print("请求体:", out)
    for n in ("裤长", "裤内长", "腰围全围", "臀围全围"):
        print("  %-8s %s" % (n, VALUES[n]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
