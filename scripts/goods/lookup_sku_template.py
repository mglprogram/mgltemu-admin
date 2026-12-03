# -*- coding: utf-8 -*-
"""按货号查模板库，并可导出成可直接使用的 spec。

用法：
  python scripts/goods/lookup_sku_template.py BHY-2072-5SetA
  python scripts/goods/lookup_sku_template.py 2072          # 模糊匹配
  python scripts/goods/lookup_sku_template.py --list        # 列出全部
  python scripts/goods/lookup_sku_template.py BHY-2072-5SetA --export-spec out/x.json
"""
import argparse
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(r"D:\AI-workplace\TEMU")
DB = ROOT / "data" / "temu-publish" / "sku_templates.json"


def load() -> dict:
    if not DB.is_file():
        raise SystemExit("模板库不存在：%s\n先跑 build_sku_templates.py" % DB)
    return json.loads(DB.read_text(encoding="utf-8"))["templates"]


def to_spec(t: dict) -> dict:
    """模板 → 可直接喂给 run_temu_publish.py 的 spec（货号/价格留空待改）"""
    return {
        "cat_id": t.get("cat_id"),
        "sites": ["美国站"],
        "warehouses": ["恒信加州3", "加州三仓"],
        "title": t.get("title"),
        "title_en": t.get("title"),
        "attributes": t.get("attributes") or {},
        "size_profile": "top",
        "size_template_id": (t.get("size_template_ids") or [None])[0],
        "size_values": {
            sz: {k: v for k, v in row.items()}
            for sz, row in (t.get("size_rows") or {}).items()
        },
        "ext_code": t["ext_code"],
        "color": t.get("color"),
        "images": [],
        "default_volume_cm": t.get("volume_cm") or [30, 25, 4],
        "sizes": {
            s["size"]: {
                "ext_code": s.get("ext_code"),
                "price_usd": s.get("price_usd"),
                "weight_g": s.get("weight_g"),
                "stock": 0,
            } for s in t.get("skus") or []
        },
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="按货号查 TEMU 模板库")
    ap.add_argument("query", nargs="?", default="", help="货号（支持片段匹配）")
    ap.add_argument("--list", action="store_true", help="列出全部货号")
    ap.add_argument("--json", action="store_true", help="输出原始 JSON")
    ap.add_argument("--export-spec", default="", help="导出成 spec JSON")
    a = ap.parse_args(argv)

    tpls = load()

    if a.list or not a.query:
        print("共 %d 个货号：\n" % len(tpls))
        for code in sorted(tpls):
            t = tpls[code]
            price = next((s["price_usd"] for s in t["skus"] if s.get("price_usd")), None)
            print("  %-24s %-8s %-9s %s" % (
                code, t.get("color") or "-",
                ("$%.2f" % price) if price else "-",
                t.get("title") or ""))
        return 0

    q = a.query.strip().upper()
    keys = [k for k in tpls if q in k.upper()]
    if not keys:
        print("没找到 %r" % a.query)
        print("试试：", ", ".join(sorted(tpls)[:8]), "...")
        return 2
    if len(keys) > 1 and q not in tpls:
        print("匹配到 %d 个，请缩小范围：\n" % len(keys))
        for k in sorted(keys):
            print("  ", k)
        return 2

    code = keys[0] if q in tpls else sorted(keys)[0]
    t = tpls[code]

    if a.export_spec:
        sp = to_spec(t)
        p = Path(a.export_spec)
        if not p.is_absolute():
            p = ROOT / p
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(sp, ensure_ascii=False, indent=2), encoding="utf-8")
        print("已导出 spec:", p)
        return 0

    if a.json:
        print(json.dumps(t, ensure_ascii=False, indent=1))
        return 0

    print("货号：", t["ext_code"])
    print("标题：", t.get("title"))
    print("类目：", t.get("category") or "-", "(cat_id=%s)" % t.get("cat_id"))
    print("颜色：", t.get("color") or "-")
    print("体积：", "×".join(str(x) for x in (t.get("volume_cm") or [])), "cm")
    print("尺码表：", t.get("size_template_ids"),
          "(", ", ".join(str(x) for x in t.get("size_template_names") or []), ")")
    print("后台：", ("在，productId=%s" % t.get("product_id"))
          if t.get("in_backend") else "已不在后台")
    print("来源：", t.get("spec_file"))
    print("\n尺码明细：")
    cols = list(next(iter(t["size_rows"].values()), {}).keys()) if t["size_rows"] else []
    print("  %-5s %-26s %-8s %-9s %s" % ("尺码", "SKU货号", "价格", "重量g", " | ".join(cols)))
    for s in t.get("skus") or []:
        vals = t["size_rows"].get(s["size"], {})
        print("  %-5s %-26s %-8s %-9s %s" % (
            s["size"], s.get("ext_code") or "-",
            ("$%.2f" % s["price_usd"]) if s.get("price_usd") else "-",
            s.get("weight_g") or "-",
            " | ".join(str(v) for v in vals.values())))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
