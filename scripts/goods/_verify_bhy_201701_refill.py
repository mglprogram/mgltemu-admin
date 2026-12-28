# -*- coding: utf-8 -*-
"""BHY 201701 两草稿属性/销售规格重填后的最终只读回读校验。

用法: python scripts/goods/_verify_bhy_201701_refill.py
读取 out/draft/draft_<id>_*.json 的最新回读，与改前快照对比图片列表，
并按用户验收口径逐项断言（只读，不调任何写接口）。
"""
import glob
import io
import json
import os
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"D:\AI-workplace\TEMU")
SIZES = {"S": 10004, "M": 9005, "L": 11002, "XL": 12003, "XXL": 8002}
WEIGHTS = [180, 190, 200, 210, 220]
INIT = {
    "55753681687": ROOT / "out/draft/draft_55753681687_20261228-172216.json",
    "52901130707": ROOT / "out/draft/draft_52901130707_20261228-172218.json",
}
CASES = [
    {"draft": "55753681687", "skc": "BHY-201701-1B", "qty": "1件", "nimg": 8},
    {"draft": "52901130707", "skc": "BHY-201701-2B", "qty": "2件", "nimg": 7},
]


def latest(did):
    fs = sorted(glob.glob(str(ROOT / "out/draft" / ("draft_%s_*.json" % did))), key=os.path.getmtime)
    return Path(fs[-1])


def flat_prop(p):
    return {"name": p.get("propName"), "vid": p.get("vid"), "value": str(p.get("propValue") or ""),
            "number": str(p.get("numberInputValue") or "")}


def main():
    report = {}
    all_ok = True
    for c in CASES:
        did = c["draft"]
        lf = latest(did)
        d = json.loads(lf.read_text(encoding="utf-8"))["result"]
        pre = json.loads(INIT[did].read_text(encoding="utf-8"))["result"]
        checks = []

        def chk(name, ok, detail=""):
            checks.append({"name": name, "ok": bool(ok), "detail": detail})

        # ---------- SKC / SKU 销售规格 ----------
        skcs = d.get("productSkcList") or []
        chk("1 个 SKC，货号正确", len(skcs) == 1 and skcs[0].get("extCode") == c["skc"],
            [k.get("extCode") for k in skcs])
        skc_specs = (skcs[0].get("productSkcSpecList") or []) if skcs else []
        col_skc = next((s for s in skc_specs if s.get("parentSpecId") == 1001), None)
        chk("SKC 主规格 = 颜色 BLACK(19848)",
            len(skc_specs) == 1 and col_skc and col_skc.get("parentSpecName") == "颜色"
            and col_skc.get("specId") == 19848 and col_skc.get("specName") == "BLACK",
            col_skc)
        skus = (skcs[0].get("productSkuList") or []) if skcs else []
        chk("5 个 SKU 且货号后缀 S~XXL", len(skus) == 5
            and [s.get("extCode") for s in skus] == ["%s-%s" % (c["skc"], z) for z in WEIGHTS_Z],
            [s.get("extCode") for s in skus])
        sku_detail = []
        sku_ok = len(skus) == 5
        for i, sku in enumerate(skus):
            sp = {x.get("parentSpecId"): x for x in (sku.get("productSkuSpecList") or [])}
            sz = list(SIZES)[i] if i < 5 else "?"
            colok = bool(sp.get(1001) and sp[1001].get("parentSpecName") == "颜色"
                         and sp[1001].get("specId") == 19848 and sp[1001].get("specName") == "BLACK")
            szok = bool(sp.get(3001) and sp[3001].get("parentSpecName") == "尺码"
                        and sp[3001].get("specName") == sz and sp[3001].get("specId") == SIZES.get(sz))
            wt = ((sku.get("productSkuWhExtAttr") or {}).get("productSkuWeight") or {})
            wtok = i < 5 and wt.get("value") == WEIGHTS[i] * 1000 and str(wt.get("inputValue")) == str(WEIGHTS[i]) and wt.get("inputUnit") == "g"
            prices = sku.get("siteSupplierPrices") or []
            priceok = bool(prices) and all(p.get("supplierPrice") == 1599 for p in prices)
            ok = colok and szok and wtok and priceok and len(sp) == 2
            sku_ok = sku_ok and ok
            sku_detail.append("SKU %s | 颜色=%s/%s | 尺码=%s/%s | g=%s | 分=%s | %s" % (
                sku.get("extCode"), sp.get(1001, {}).get("specName"), sp.get(1001, {}).get("specId"),
                sp.get(3001, {}).get("specName"), sp.get(3001, {}).get("specId"),
                wt.get("inputValue"), [p.get("supplierPrice") for p in prices], "OK" if ok else "FAIL"))
        chk("每个 SKU = 颜色 BLACK(1001/19848) + 尺码(3001/specId 映射)，重量 180~220g，价格 1599", sku_ok, sku_detail)

        # ---------- 顶层销售规格定义 productSpecPropertyVOS ----------
        vos = d.get("productSpecPropertyVOS") or []
        vcol = [v for v in vos if v.get("parentSpecId") == 1001]
        vsz = [v for v in vos if v.get("parentSpecId") == 3001]
        chk("productSpecPropertyVOS 含颜色 BLACK(19848) 1 条",
            len(vcol) == 1 and vcol[0].get("propName") == "颜色" and vcol[0].get("specId") == 19848 and vcol[0].get("propValue") == "BLACK",
            [{k: vcol[0].get(k) for k in ("propName", "parentSpecId", "specId", "propValue", "vid", "valueGroupId", "valueGroupName")}] if vcol else [])
        vsz_ok = len(vsz) == 5 and all(v.get("propName") == "尺码" and v.get("propValue") == z and v.get("specId") == SIZES[z] for v, z in zip(vsz, SIZES))
        chk("productSpecPropertyVOS 含尺码 5 条 specId 正确", vsz_ok, [(v.get("propValue"), v.get("specId"), v.get("vid")) for v in vsz])
        chk("productSpecPropertyVOS 无旧腰带尺寸残留", not any(v.get("parentSpecId") == 45720176 or v.get("propValue") in ("腰带尺寸",) or v.get("propName") == "腰带尺寸" for v in vos),
            [(v.get("propName"), v.get("parentSpecId")) for v in vos])

        # ---------- 商品属性 ----------
        plist = [flat_prop(p) for p in (d.get("productPropertyList") or [])]
        byname = {}
        for p in plist:
            byname.setdefault(p["name"], []).append(p)

        def val1(name):
            xs = byname.get(name) or []
            return xs[0]["value"] if len(xs) == 1 else None

        EXPECT = {
            "材质": "聚酯纤维(涤纶）", "基布成分": "聚酯纤维(涤纶)Polyester", "控制水平": "中", "闭合类型": "拉链",
            "织造方式": "针织(含钩织、毛织面料)", "护理说明": "可机洗且不可干洗",
            "面料纹理1": "光面", "面料纹理2": "光面", "里料纹理": "无里料/无内衬",
            "面料克重1（g/m²)": "180", "面料克重2（g/m²)": "180", "里料克重（g/m²)": "180",
            "内里是否加绒": "否", "是否含PFAS物质": "否", "数量": c["qty"], "款式来源": "打版款",
        }
        for k, want in EXPECT.items():
            got = val1(k)
            chk("属性 %s = %s" % (k, want), got == want, "got=%r" % got)
        comp = [(p["value"], p["number"]) for p in (byname.get("成分") or [])]
        chk("成分 = 聚酯纤维(涤纶)Polyester 95% + 氨纶Elastane 5%",
            comp == [("聚酯纤维(涤纶)Polyester", "95.00"), ("氨纶Elastane", "5.00")], comp)
        adv = [(p["value"], p["vid"]) for p in (byname.get("产品优势") or [])]
        chk("产品优势 单选仅 瘦身(vid 12129)", adv == [("瘦身", 12129)], adv)
        for k in ("品牌名", "系列线", "风格"):
            chk("属性 %s 留空未填" % k, k not in byname, byname.get(k))
        chk("属性总计 19 条值 / 18 个唯一属性名", len(plist) == 19 and len(byname) == 18,
            "values=%d names=%d" % (len(plist), len(byname)))

        # ---------- 尺码表 ----------
        st = d.get("sizeTemplateIds")
        chk("sizeTemplateIds == [17596005533725]", st == [17596005533725] and d.get("sizeTemplateId") == 17596005533725 and 17596005533725 in (d.get("showSizeTemplateIds") or []),
            {"sizeTemplateId": d.get("sizeTemplateId"), "sizeTemplateIds": st, "showSizeTemplateIds": d.get("showSizeTemplateIds")})

        # ---------- 图片未改动 ----------
        car = d.get("carouselImageUrls") or []
        chk("carousel 数 = %d 且与改前快照完全一致" % c["nimg"], len(car) == c["nimg"] and car == (pre.get("carouselImageUrls") or []),
            "now=%d pre=%d identical=%s" % (len(car), len(pre.get("carouselImageUrls") or []), car == (pre.get("carouselImageUrls") or [])))
        chk("materialImgUrl 与改前一致", d.get("materialImgUrl") == pre.get("materialImgUrl"), d.get("materialImgUrl"))
        pv = (skcs[0].get("previewImgUrls") or []) if skcs else []
        chk("SKC previewImgUrls = %d 张且与改前一致" % c["nimg"], len(pv) == c["nimg"] and pv == (pre["productSkcList"][0].get("previewImgUrls") or []),
            "now=%d pre=%d identical=%s" % (len(pv), len(pre["productSkcList"][0].get("previewImgUrls") or []), pv == (pre["productSkcList"][0].get("previewImgUrls") or [])))
        chk("colorImageUrl 与改前一致", (skcs[0].get("colorImageUrl") if skcs else None) == (pre["productSkcList"][0].get("colorImageUrl") if pre.get("productSkcList") else None), (skcs[0].get("colorImageUrl") if skcs else None))

        ok = all(x["ok"] for x in checks)
        all_ok = all_ok and ok
        report[did] = {"file": lf.name, "snapshot_pre": INIT[did].name, "ok": ok, "checks": checks}
        print("=" * 100)
        print("DRAFT", did, c["skc"], "| readback file:", lf.name, "| OVERALL:", "PASS" if ok else "FAIL")
        for x in checks:
            print("  [%s] %s%s" % ("PASS" if x["ok"] else "FAIL", x["name"], ("  :: " + str(x["detail"])[:400]) if (x["ok"] and x["name"].startswith(("每个 SKU", "productSpecPropertyVOS"))) else ("  :: " + str(x["detail"])[:400] if not x["ok"] else "")))
    out = ROOT / "out/temu-publish/verify_bhy_201701_refill.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print("\nreport ->", out)
    print("ALL_OK =", all_ok)
    return 0 if all_ok else 1


WEIGHTS_Z = list(SIZES)
if __name__ == "__main__":
    raise SystemExit(main())
