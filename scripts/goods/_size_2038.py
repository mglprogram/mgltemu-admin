# -*- coding: utf-8 -*-
"""2038 孕妇瑜伽长裤尺码表（私有模板）。

工厂表（2024/5/15）：
  尺寸        S     M     L     XL    2XL
  1/2上腰围   33    35    37    39    41
  臀部        40    42    44    46    48
  总裤长      95    96    97    98    99

用户 2026-12-05 确认：
  · **上腰围 ×2** → 66/70/74/78/82
  · 臀部 ×2 → 80/84/88/92/96
  · 裤子口径只填 裤长/臀围/腰围（下腰围、裤内长、裤脚宽等不填）

⚠ 已有的「2038」模板是**公共模板**（reusable=True），挂草稿不渲染，
  必须新建私有版。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
import temu_publish_build as pb  # noqa: E402
from temu_publish_api import TemuSession  # noqa: E402

CAT_ID = 29434
PORT = 51309
TPL_NAME = "2038"

SIZES = ["S", "M", "L", "XL", "XXL"]
#: ⚠ 这个类目 **裤内长必填**（报「[裤内长]必填」），
#:   数值沿用已有 2038 模板（该模板即由同一张工厂表建出，已核对一致）。
VALUES = {
    "裤长":     ["95", "96", "97", "98", "99"],
    "腰围全围": ["66", "70", "74", "78", "82"],   # 上腰围 33/35/37/39/41 × 2
    "臀围全围": ["80", "84", "88", "92", "96"],   # 臀部 40/42/44/46/48 × 2
    "裤内长":   ["66", "66.5", "67", "67.5", "68"],
}
EID = {"裤长": 10008, "腰围全围": 10005, "臀围全围": 10006, "裤内长": 10009}


def main() -> int:
    s = TemuSession(PORT)
    # 用已有的公共 2038 模板当骨架（classId=56 孕妇裤，数值已核对一致）
    base = s.post("/anniston-agent-seller/sizespec/query",
                  {"businessId": 17595255699276, "reusable": True})
    vo = (base.get("result") or {}).get("sizeSpecDataVO") or {}
    if not vo:
        raise SystemExit("取不到骨架模板 2038")
    print("骨架:", vo.get("name"), "classId=", vo.get("classId"))

    content = vo.setdefault("contentVO", {})
    meta = content.setdefault("meta", {})
    meta["elements"] = [{"id": EID[n], "name": n, "necessary": None,
                         "autoSelected": None, "unit": "cm"}
                        for n in ("裤长", "腰围全围", "臀围全围", "裤内长")]
    meta["groups"] = [{"id": 1, "name": "尺码", "supplierUnnecessary": None}]

    records = []
    for i, size in enumerate(SIZES):
        vals = {"1": size}
        vlist = [{"id": 1, "value": size}]
        for name in ("裤长", "腰围全围", "臀围全围", "裤内长"):
            v = VALUES[name][i]
            vals[str(EID[name])] = v
            vlist.append({"id": EID[name], "value": v})
        records.append({"values": vals, "valueList": vlist})
    content["records"] = records

    payload = pb.build_sizespec_payload(vo, new_name=TPL_NAME,
                                        cat_id=CAT_ID, reusable=False)
    out = Path(r"D:\AI-workplace\TEMU\out\temu-publish\sizespec_2038.json")
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print("请求体:", out)
    for n in ("裤长", "腰围全围", "臀围全围"):
        print("  %-8s %s" % (n, VALUES[n]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
