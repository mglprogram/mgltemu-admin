# -*- coding: utf-8 -*-
"""2072 尺码表：S/M/L/XL/2XL/3XL 六码。

工厂表（截图 2026-03-15 版）：
  衣长   72  73  74  75  77  79
  肩宽   50  51  52  54  56  58
  胸围  108 114 120 126 132 140
  摆围  110 116 122 128 134 142
  袖长   23 23.5 24 24.5 25.5 26
  袖口   20 20.5 21 21.5 22 22.5
  袖臂   26 26.5 27 27.5 28 28.5

用户 2026-12-03：**胸围不乘 2**（工厂表里已经是全围口径）。

口径（沿用 2026-11-26 定的）：上衣只填 衣长 / 胸围全围 / 袖长。
其余（肩宽/摆围/袖口/袖臂）不填 —— 按用户定的一贯口径。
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
TPL_NAME = "2072"

#: ⚠ 只上 S/M/L/XL/XXL 五码（用户 2026-12-03 确认）：
#:   类目 31909 的标准尺码最大只到 XXL，没有 2XL/3XL；
#:   自定义尺码与自定义颜色一样有「后台不生成 SKU 行」的风险，不用。
#:   工厂表的 3XL 一列（衣长79/胸围140/袖长26）故舍弃。
SIZES = ["S", "M", "L", "XL", "XXL"]
VALUES = {
    "衣长":      ["72", "73", "74", "75", "77"],
    "胸围全围":  ["108", "114", "120", "126", "132"],
    "袖长":      ["23", "23.5", "24", "24.5", "25.5"],
}

#: 元素 id（与 202310 那批模板一致：10003=衣长、10002=胸围全围、10004=袖长）
EID = {"衣长": 10003, "胸围全围": 10002, "袖长": 10004}
#: 尺码值的 specId（取自历史模板，2XL/3XL 用模板里已有的 id）
SIZE_SPEC = {
    "S": (315, 10004), "M": (317, 9005), "L": (319, 11002),
    "XL": (320, 12003), "XXL": (321, 8002),
}


def main() -> int:
    sess = TemuSession(PORT)
    # 借一个已有的 5 码私有模板当骨架（classId=5 女上装）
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
        pid, spec_id = SIZE_SPEC.get(size, (400 + i, 13000 + i))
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
    out = Path(r"D:\AI-workplace\TEMU\out\temu-publish\sizespec_2072.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print("请求体:", out)
    print("尺码:", SIZES)
    for name in ("衣长", "胸围全围", "袖长"):
        print("  %-8s %s" % (name, VALUES[name]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
