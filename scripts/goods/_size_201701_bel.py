# -*- coding: utf-8 -*-
"""BEL 201701-1B / 201701-2B 收腹带私有尺码表。

工厂尺码表（201701 束腰-单腰带，用户截图，只上前 5 码）：
  尺码   腹围-拉链款(cm)  高度(cm)
  S      64               29
  M      68               30
  L      74               31
  XL     80               32
  XXL    84               33

类目 29116 收腹带（BEL，端口 64155）。
按用户口径：腹围对应「腰围全围」(id=10005) 填 64/68/74/80/84，
高度对应「裤长」(id=10008) 填 29/30/31/32/33。
⚠ 公共模板挂草稿不渲染，必须建私有模板（reusable=False, localSizeSource=1, catId=29116）。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
import temu_publish_build as pb  # noqa: E402
from temu_publish_api import TemuSession  # noqa: E402

CAT_ID = 29116
PORT = 64155
BONE = 17595884849510   # 店铺公共 307001（classId=80，含 腰围全围/臀围全围/裤长）

SIZES = ["S", "M", "L", "XL", "XXL"]
VALUES = {
    "腰围全围": ["64", "68", "74", "80", "84"],   # 工厂腹围-拉链款(cm)
    "裤长":     ["29", "30", "31", "32", "33"],   # 工厂高度(cm)
}
EID = {"腰围全围": 10005, "裤长": 10008}
ELEMENTS = ["腰围全围", "裤长"]


def main() -> int:
    s = TemuSession(PORT)
    base = s.post("/anniston-agent-seller/sizespec/query",
                  {"businessId": BONE, "reusable": True})
    vo = (base.get("result") or {}).get("sizeSpecDataVO") or {}
    if not vo:
        raise SystemExit("取不到骨架模板 %s" % BONE)
    print("骨架:", vo.get("name"), "classId=", vo.get("classId"))

    content = vo.setdefault("contentVO", {})
    meta = content.setdefault("meta", {})
    id_of = {str(e.get("name")): int(e.get("id"))
             for e in (meta.get("elements") or [])}
    print("骨架元素:", id_of)
    for n in ELEMENTS:
        if n in id_of:
            EID[n] = id_of[n]

    meta["elements"] = [{"id": EID[n], "name": n, "necessary": None,
                         "autoSelected": None, "unit": "cm"} for n in ELEMENTS]
    meta["groups"] = [{"id": 1, "name": "尺码", "supplierUnnecessary": None}]
    content["localSizeSource"] = 1

    records = []
    for i, size in enumerate(SIZES):
        vals = {"1": size}
        vlist = [{"id": 1, "value": size}]
        for n in ELEMENTS:
            vals[str(EID[n])] = VALUES[n][i]
            vlist.append({"id": EID[n], "value": VALUES[n][i]})
        records.append({"values": vals, "valueList": vlist})
    content["records"] = records

    payload = pb.build_sizespec_payload(vo, new_name="201701",
                                        cat_id=CAT_ID, reusable=False)
    payload["content"]["localSizeSource"] = 1
    out = Path(r"D:\AI-workplace\TEMU\out\temu-publish\sizespec_201701_bel.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print("请求体:", out)
    print("  catId=%s classId=%s reusable=%s localSizeSource=%s"
          % (payload.get("catId"), payload.get("classId"),
             payload.get("reusable"), payload["content"].get("localSizeSource")))
    for n in ELEMENTS:
        print("  %-8s %s" % (n, VALUES[n]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
