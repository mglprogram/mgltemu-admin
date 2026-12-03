# -*- coding: utf-8 -*-
"""从 sku_templates.json 生成人读版索引 docs/temu-sku-templates.md。"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(r"D:\AI-workplace\TEMU")
SRC = ROOT / "data" / "temu-publish" / "sku_templates.json"
DST = ROOT / "docs" / "temu-sku-templates.md"


def main() -> int:
    data = json.loads(SRC.read_text(encoding="utf-8"))
    tpls = data["templates"]

    lines = [
        "# TEMU 货号模板库",
        "",
        f"共 **{len(tpls)}** 个已上过的货号（店铺 {data['store']}）。",
        "",
        "数据源：本地 spec + 后台 `skc/pageQuery` + `sizespec/query` 回读核对。",
        "结构体在 `data/temu-publish/sku_templates.json`；本文件是索引。",
        "",
        "## 一览",
        "",
        "| 货号 | 颜色 | 价格 | 尺码 | 尺码表 | 后台 |",
        "|---|---|---|---|---|---|",
    ]
    for code in sorted(tpls):
        t = tpls[code]
        price = next((s["price_usd"] for s in t["skus"] if s.get("price_usd")), None)
        lines.append("| `%s` | %s | %s | %s | %s | %s |" % (
            code,
            t.get("color") or "-",
            ("$%.2f" % price) if price else "-",
            "/".join(t["size_rows"].keys()) or "-",
            "/".join(str(x) for x in t.get("size_template_names") or []) or "-",
            "在" if t.get("in_backend") else "已不在",
        ))

    lines += ["", "## 明细", ""]

    for code in sorted(tpls):
        t = tpls[code]
        lines.append(f"### `{code}`")
        lines.append("")
        lines.append(f"- 标题：{t.get('title') or '-'}")
        lines.append(f"- 类目：{t.get('category') or '-'}")
        lines.append(f"- 颜色：{t.get('color') or '-'}")
        if t.get("group"):
            lines.append(f"- 同组货号：`{t['group']}` 等（多复色）")
        lines.append(f"- 尺码表：{t.get('size_template_ids')} "
                     f"({', '.join(str(x) for x in t.get('size_template_names') or [])})")
        lines.append(f"- 体积：{'×'.join(str(x) for x in (t.get('volume_cm') or []))} cm")
        lines.append(f"- backend productId：{t.get('product_id') or '—'}（"
                     f"{'仍在后台' if t.get('in_backend') else '已不在后台'}）")
        lines.append(f"- 来源 spec：`{t.get('spec_file')}`")
        lines.append("")
        lines.append("| 尺码 | 货号 | 价格 | 重量(g) | " +
                     " | ".join(t["size_rows"].get(next(iter(t["size_rows"]), ""), {}).keys()) + " |")
        lines.append("|---|---|---|---|" + "---|" * (
            len(t["size_rows"].get(next(iter(t["size_rows"]), ""), {}))))
        for s in t["skus"]:
            vals = t["size_rows"].get(s["size"], {})
            lines.append("| %s | `%s` | $%s | %s | %s |" % (
                s["size"], s.get("ext_code"), s.get("price_usd"),
                s.get("weight_g"),
                " | ".join(str(v) for v in vals.values()),
            ))
        lines.append("")

    DST.parent.mkdir(parents=True, exist_ok=True)
    DST.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("写出:", DST, "（", len(lines), "行）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
