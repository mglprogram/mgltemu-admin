# -*- coding: utf-8 -*-
"""生成「货号 → 模板」数据库（只读，不改后台）。

★ 关键发现（2026-12-03）：
  草稿箱的 `productDraftId` 与 `skc/pageQuery` 的 `productId` **是两套 ID，
  互不相交**；同一个商品在两边 ID 不同，唯一稳定的关联键是
  **sizeTemplateIds（尺码表模板 ID）**。

数据来源：
  ① 本地 out/**/spec_*.json —— 建链接时的完整输入（货号/颜色/尺码/价格/重量/属性）
     这是最可靠的一手资料
  ② skc/pageQuery —— 确认商品是否还在、productId、类目全路径
  ③ sizespec/query —— 回填尺码表真实数值

关联：spec.size_template_id / size_template_ids  ←→  商品.sizeTemplateIds

产物：
  data/temu-publish/sku_templates.json
  docs/temu-sku-templates.md
"""
import glob
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
from temu_publish_api import TemuSession  # noqa: E402

ROOT = Path(r"D:\AI-workplace\TEMU")
OUT_JSON = ROOT / "data" / "temu-publish" / "sku_templates.json"
OUT_MD = ROOT / "docs" / "temu-sku-templates.md"
PORT = 59582
STORE = "BHY"


def size_table(vo: dict) -> dict:
    c = vo.get("contentVO") or {}
    id2n = {str(e.get("id")): str(e.get("name"))
            for e in ((c.get("meta") or {}).get("elements") or [])}
    out = {}
    for rec in c.get("records") or []:
        v = rec.get("values") or {}
        sz = str(v.get("1") or "").strip()
        if sz:
            out[sz] = {id2n.get(k, k): x for k, x in v.items() if k != "1"}
    return out


def load_specs() -> list[dict]:
    out = []
    for f in sorted(glob.glob(str(ROOT / "out" / "**" / "spec_*.json"), recursive=True)):
        try:
            d = json.loads(Path(f).read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(d, dict):
            continue
        rel = str(Path(f).relative_to(ROOT)).replace("\\", "/")
        tids = []
        if d.get("size_template_id"):
            tids.append(int(d["size_template_id"]))
        tids += [int(x) for x in (d.get("size_template_ids") or [])]
        d["_file"] = rel
        d["_tids"] = tids
        out.append(d)
    return out


def codes_of(spec: dict) -> list[str]:
    """spec 里出现的所有货号"""
    if spec.get("skcs"):
        return [s.get("ext_code") for s in spec["skcs"] if s.get("ext_code")]
    return [spec["ext_code"]] if spec.get("ext_code") else []


def main() -> int:
    s = TemuSession(PORT)
    s.mallid = s.get_mallid()

    specs = load_specs()
    print("本地 spec 共 %d 个" % len(specs))

    # ---- 商品清单（去重）----
    seen: dict[int, dict] = {}
    for pg in (1, 2, 3):
        r = s.post("/visage-agent-seller/product/skc/pageQuery",
                   {"page": pg, "pageSize": 200})
        batch = (r.get("result") or {}).get("pageItems") or []
        for it in batch:
            pid = int(it.get("productId") or 0)
            if pid and pid not in seen:
                seen[pid] = it
        if len(batch) < 200:
            break
    print("后台商品 %d 个" % len(seen))

    # tpl id → productId
    tpl2pid: dict[int, int] = {}
    for pid, it in seen.items():
        for t in (it.get("sizeTemplateIds") or []):
            tpl2pid.setdefault(int(t), pid)

    tpl_cache: dict[int, dict] = {}

    def get_tpl(tid: int) -> dict:
        if tid not in tpl_cache:
            rr = s.post("/anniston-agent-seller/sizespec/query",
                        {"businessId": tid, "reusable": False})
            tpl_cache[tid] = (rr.get("result") or {}).get("sizeSpecDataVO") or {}
        return tpl_cache[tid]

    templates: dict[str, dict] = {}

    for sp in specs:
        codes = codes_of(sp)
        if not codes:
            continue
        # 只在**这份 spec 自己的**模板里找商品，不能跨 spec 借用
        pid = next((tpl2pid[t] for t in sp["_tids"] if t in tpl2pid), None)

        size_rows, tpl_names = {}, []
        for t in sp["_tids"]:
            vo = get_tpl(t)
            if vo:
                tpl_names.append(vo.get("name"))
                for sz, row in size_table(vo).items():
                    size_rows.setdefault(sz, {}).update(row)
        if not size_rows and sp.get("size_values"):
            for sz, row in sp["size_values"].items():
                size_rows[sz] = {k: str(v) for k, v in row.items()}

        item = seen.get(pid) or {}
        cats = item.get("categories") or {}
        path, ids = [], []
        for i in range(1, 11):
            c = cats.get("cat%d" % i) or {}
            if c.get("catId"):
                path.append(c.get("catName"))
                ids.append(c.get("catId"))

        for code in codes:
            # ⚠ 同一货号可能出现在多份 spec 里（早期单建 + 后期合并成多复色）。
            #   以后写的为准（glob 已排序，后出现的覆盖前面的）。
            tpl = {
                "ext_code": code,
                "group": codes[0] if len(codes) > 1 else None,
                "spec_file": sp["_file"],
                "cat_id": sp.get("cat_id"),
                "category": " > ".join(path) if path else None,
                "title": sp.get("title_en") or sp.get("title"),
                "color": None,
                "size_template_ids": sp["_tids"],
                "size_template_names": tpl_names,
                "size_rows": size_rows,
                "attributes": sp.get("attributes") or {},
                "skus": [],
                "in_backend": pid is not None,
                "product_id": pid,
                "volume_cm": sp.get("default_volume_cm"),
            }
            # 颜色/价格/重量：单 SKC 与多 SKC 两种结构
            if sp.get("skcs"):
                for skc in sp["skcs"]:
                    if skc.get("ext_code") != code:
                        continue
                    tpl["color"] = skc.get("color")
                    for sz, v in (skc.get("sizes") or {}).items():
                        tpl["skus"].append({
                            "size": sz, "ext_code": v.get("ext_code"),
                            "price_usd": v.get("price_usd"),
                            "weight_g": v.get("weight_g"),
                        })
            else:
                tpl["color"] = sp.get("color")
                for sz, v in (sp.get("sizes") or {}).items():
                    tpl["skus"].append({
                        "size": sz, "ext_code": v.get("ext_code"),
                        "price_usd": v.get("price_usd"),
                        "weight_g": v.get("weight_g"),
                    })
            tpl["volume_cm"] = sp.get("default_volume_cm")
            if tpl["skus"]:
                templates[code] = tpl

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps({
        "store": STORE,
        "note": "来源：本地 spec + skc/pageQuery + sizespec/query；只读，不含凭证",
        "count": len(templates),
        "templates": templates,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print("写出 %s，共 %d 个货号" % (OUT_JSON, len(templates)))
    for k in sorted(templates):
        t = templates[k]
        print("  %-24s pid=%-12s 后台=%-5s 码=%-22s 价=%s"
              % (k, t["product_id"] or "-", t["in_backend"],
                 ",".join(t["size_rows"].keys()) or "-",
                 ",".join(str(x["price_usd"]) for x in t["skus"][:1]) or "-"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
