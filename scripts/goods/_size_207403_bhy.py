# -*- coding: utf-8 -*-
"""BHY 207403-5SetA 女士阳离子运动短裤 5 件套 —— 商品私有尺码表（classId=6 下装）。

用户工厂图「女士阳离子短裤」→ 类目 34661 标准四要素：
  尺码   腰围全围  臀围全围  裤长  裤内长
  S      66        93        34    10
  M      71        99        35    10.5
  L      76        106       36    11
  XL     85        114       37    11.5
  XXL    93        121       38    12
  · 腰围 = 工厂「腰围-半围」×2：33/35.5/38/42.5/46.5 → 66/71/76/85/93
  · 臀围 = 工厂「坐围（含腰顶18cm 3点V量）」：93/99/106/114/121
  · 裤长 = 工厂「外长（含腰）」：34/35/36/37/38
  · 裤内长 = 工厂「内长」：10/10.5/11/11.5/12
  · 脚口、口袋长模板无此项，不填。

⚠ 公共模板挂草稿不渲染 ⇒ 必须建商品私有模板
  （reusable=False, content.localSizeSource=1, catId=34661, classId=6）。
骨架：BHY 店公共 207310-下装（17595945899759，classId=6，四要素齐全）。

用法：
  python scripts/goods/_size_207403_bhy.py            # 只落盘请求体（预览，不写后台）
  python scripts/goods/_size_207403_bhy.py --create   # createSizeSpec 并回读确认
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
import temu_publish_build as pb  # noqa: E402
from temu_publish_api import TemuSession, resolve_port  # noqa: E402

STORE = "BHY"
CAT_ID = 34661
TPL_NAME = "207403"
BONE = 17595945899759   # BHY 公共 207310-下装（classId=6）

OUT = Path(r"D:\AI-workplace\TEMU\out\207403-bhy")

SIZES = ["S", "M", "L", "XL", "XXL"]
ELEMENTS = ["腰围全围", "臀围全围", "裤长", "裤内长"]
VALUES = {
    "腰围全围": ["66", "71", "76", "85", "93"],
    "臀围全围": ["93", "99", "106", "114", "121"],
    "裤长":     ["34", "35", "36", "37", "38"],
    "裤内长":   ["10", "10.5", "11", "11.5", "12"],
}
EID = {"腰围全围": 10005, "臀围全围": 10006, "裤长": 10008, "裤内长": 10009}


def build_payload(port: int) -> dict:
    s = TemuSession(port)
    base = s.post("/anniston-agent-seller/sizespec/query",
                  {"businessId": BONE, "reusable": True})
    vo = (base.get("result") or {}).get("sizeSpecDataVO") or {}
    if not vo:
        raise SystemExit("取不到骨架模板 %s" % BONE)
    print("骨架: %s businessId=%s classId=%s supplierId=%s"
          % (vo.get("name"), vo.get("businessId"), vo.get("classId"), vo.get("supplierId")))
    if int(vo.get("classId") or 0) != 6:
        raise SystemExit("骨架 classId=%s 不是 6（下装）" % vo.get("classId"))

    content = vo.setdefault("contentVO", {})
    meta = content.setdefault("meta", {})
    id_of = {str(e.get("name")): int(e.get("id"))
             for e in (meta.get("elements") or [])}
    print("骨架元素:", id_of)
    for n in ELEMENTS:
        if n in id_of:
            EID[n] = id_of[n]
    missing_vals = [n for n in ELEMENTS if n not in id_of]
    if missing_vals:
        raise SystemExit("骨架缺元素: %s" % missing_vals)
    name_of = {int(e.get("id")): str(e.get("name")) for e in (meta.get("elements") or [])}
    if any(name_of.get(EID[n]) != n for n in ELEMENTS):
        raise SystemExit("骨架元素 id 与名称映射不一致: %s" % name_of)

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

    payload = pb.build_sizespec_payload(vo, new_name=TPL_NAME,
                                        cat_id=CAT_ID, reusable=False)
    payload["content"]["localSizeSource"] = 1
    # 与之前成功建表口径一致：records 只带 values（build_sizespec_payload 输出）
    return payload, vo


def verify(vo2: dict) -> bool:
    """逐元素逐尺码核对回读数值 + 私有模板关键字段。"""
    summ = pb.summarize_size_spec(vo2)
    print("回读: businessId=%s name=%s classId=%s className=%s"
          % (vo2.get("businessId"), vo2.get("name"), vo2.get("classId"), vo2.get("className")))
    cv = vo2.get("contentVO") or {}
    meta = cv.get("meta") or {}
    print("  localSizeSource=%s generalSizeType=%s elements=%s"
          % (cv.get("localSizeSource"), cv.get("generalSizeType"),
             [e.get("name") for e in (meta.get("elements") or [])]))
    print("  列: %s" % " | ".join(summ["columns"]))
    ok = True
    if str(vo2.get("name")) != TPL_NAME:
        print("  ✗ name 回读=%r 期望=%r" % (vo2.get("name"), TPL_NAME))
        ok = False
    if int(vo2.get("classId") or 0) != 6:
        print("  ✗ classId 回读=%r 期望=6" % vo2.get("classId"))
        ok = False
    if int(cv.get("localSizeSource") or 0) != 1:
        print("  ✗ content.localSizeSource 回读=%r 期望=1" % cv.get("localSizeSource"))
        ok = False
    els = [(int(e.get("id")), str(e.get("name"))) for e in (meta.get("elements") or [])]
    if els != [(EID[n], n) for n in ELEMENTS]:
        print("  ✗ 元素集合不一致: %s" % els)
        ok = False

    got = {}
    for row in summ["rows"]:
        sz = str(row.get("尺码") or "").strip()
        got[sz] = row
        print("  %-4s %s" % (sz, " | ".join("%s=%s" % (k, v) for k, v in row.items() if k != "尺码")))
    for i, sz in enumerate(SIZES):
        row = got.get(sz)
        if not row:
            print("  ✗ 回读缺少尺码", sz)
            ok = False
            continue
        for n in ELEMENTS:
            col = [k for k in row if k.startswith(n + "(")]
            v = row.get(col[0]) if col else None
            if str(v) != VALUES[n][i]:
                print("  ✗ %s %s 回读=%r 期望=%r" % (sz, n, v, VALUES[n][i]))
                ok = False
    extra = [s for s in got if s not in SIZES]
    if extra:
        print("  ✗ 多出尺码:", extra)
        ok = False
    return ok


def main() -> int:
    do_create = "--create" in sys.argv
    OUT.mkdir(parents=True, exist_ok=True)
    port = resolve_port(STORE)
    print("BHY port=%s" % port)
    payload, _vo = build_payload(port)
    out = OUT / "sizespec_207403_request.json"
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print("请求体:", out)
    print("  name=%s catId=%s classId=%s reusable=%s localSizeSource=%s"
          % (payload.get("name"), payload.get("catId"), payload.get("classId"),
             payload.get("reusable"), payload["content"].get("localSizeSource")))
    for n in ELEMENTS:
        print("  %-8s %s" % (n, VALUES[n]))
    if not do_create:
        print("（未传 --create，未真正创建模板）")
        return 0

    # 幂等：若结果文件已存在且回读通过，直接复验，不重复建表
    res_path = OUT / "size_result.json"
    if res_path.exists():
        prev = json.loads(res_path.read_text(encoding="utf-8"))
        bid = int(prev.get("businessId") or 0)
        if bid:
            s = TemuSession(port)
            vo2 = s.sizespec_detail(bid, reusable=False)
            if vo2:
                print("已存在尺码表 businessId=%s，回读复验（不重复创建）" % bid)
                ok = verify(vo2)
                return 0 if ok else 2

    s = TemuSession(port)
    new_id = s.sizespec_create(payload)
    print("✓ 已新建私有尺码表 businessId=%s（name=%s）" % (new_id, TPL_NAME))
    vo2 = s.sizespec_detail(new_id, reusable=False)
    ok = verify(vo2)
    # 记录：私有查询(reusable=False)可读；公共列表是否包含（仅记录，不参与判定）
    try:
        listed = s.sizespec_list(cat_id=CAT_ID, offset=0, limit=100)
        in_public_list = any(int(x.get("businessId") or 0) == int(new_id) for x in listed)
    except Exception as e:  # noqa: BLE001
        in_public_list = None
        print("  （sizespec_list 记录失败：%s）" % e)
    print("  公共列表可见=%s（私有模板可能不可见，仅记录）" % in_public_list)
    res = {"businessId": int(new_id), "name": vo2.get("name") or TPL_NAME,
           "classId": vo2.get("classId"), "ok": ok,
           "localSizeSource": (vo2.get("contentVO") or {}).get("localSizeSource"),
           "in_public_list": in_public_list,
           "readback": pb.summarize_size_spec(vo2)}
    res_path.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    (OUT / "size_readback_raw.json").write_text(json.dumps(vo2, ensure_ascii=False, indent=1), encoding="utf-8")
    print("回读校验:", "OK ✓" if ok else "FAIL ✗")
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
