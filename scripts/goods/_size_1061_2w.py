# -*- coding: utf-8 -*-
"""BHY 1061-2W 男士白色 2 件装长袖速干上衣私有尺码表。

工厂尺码表（用户截图，胸围全围已是全围，不 ×2）：
  尺码      S     M     L     XL    XXL
  胸围全围  98    104   112   120   128
  衣长      71    73    75    77    80
  袖长      63    64    65    66    67

类目 33958 男士运动上衣（BHY，端口 61777），classId=3。
骨架用公共 1061（17595487438477，含多余 XXXL）；
⚠ 公共模板挂草稿不渲染，必须建私有模板（reusable=False, localSizeSource=1）。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
import temu_publish_build as pb  # noqa: E402
from temu_publish_api import TemuSession  # noqa: E402

CAT_ID = 33958
PORT = 61777
TPL_NAME = "1061-2W"
BONE = 17595487438477   # 公共 1061 作骨架

SIZES = ["S", "M", "L", "XL", "XXL"]
VALUES = {
    "胸围全围": ["98", "104", "112", "120", "128"],   # 已是全围，不 ×2
    "衣长":     ["71", "73", "75", "77", "80"],
    "袖长":     ["63", "64", "65", "66", "67"],
}
EID = {"胸围全围": 10002, "衣长": 10003, "袖长": 10004}


def main() -> int:
    s = TemuSession(PORT)
    base = s.post("/anniston-agent-seller/sizespec/query",
                  {"businessId": BONE, "reusable": True})
    vo = (base.get("result") or {}).get("sizeSpecDataVO") or {}
    if not vo:
        raise SystemExit("取不到骨架模板 1061")
    print("骨架:", vo.get("name"), "classId=", vo.get("classId"))

    content = vo.setdefault("contentVO", {})
    meta = content.setdefault("meta", {})
    id_of = {str(e.get("name")): int(e.get("id"))
             for e in (meta.get("elements") or [])}
    print("骨架元素:", id_of)
    for n in ("胸围全围", "衣长", "袖长"):
        if n in id_of:
            EID[n] = id_of[n]

    meta["elements"] = [{"id": EID[n], "name": n, "necessary": None,
                         "autoSelected": None, "unit": "cm"}
                        for n in ("胸围全围", "衣长", "袖长")]
    meta["groups"] = [{"id": 1, "name": "尺码", "supplierUnnecessary": None}]
    content["localSizeSource"] = 1

    records = []
    for i, size in enumerate(SIZES):
        vals = {"1": size}
        vlist = [{"id": 1, "value": size}]
        for n in ("胸围全围", "衣长", "袖长"):
            vals[str(EID[n])] = VALUES[n][i]
            vlist.append({"id": EID[n], "value": VALUES[n][i]})
        records.append({"values": vals, "valueList": vlist})
    content["records"] = records

    payload = pb.build_sizespec_payload(vo, new_name=TPL_NAME,
                                        cat_id=CAT_ID, reusable=False)
    payload["content"]["localSizeSource"] = 1
    out = Path(r"D:\AI-workplace\TEMU\out\temu-publish\sizespec_1061_2W.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print("请求体:", out)
    for n in ("胸围全围", "衣长", "袖长"):
        print("  %-8s %s" % (n, VALUES[n]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
