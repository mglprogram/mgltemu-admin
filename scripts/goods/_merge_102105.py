"""把草稿 53539186922 的 6 个复色改成标准颜色名（军绿/藏青/米白/棕/黑/灰）。

用户口径（2026-11-30）：
  「从混合色1依次改成颜色（军绿、藏青、米白、棕色、黑色、灰色），
    如果不改成这个，每个复色就没有对应的重量、价格、sku货号的填写」

即：颜色必须是**类目标准值**（有真实 specId），后台才会为每个复色渲染
出独立的重量/体积/价格/SKU货号输入行。自定义文本（混合色1）虽然能存住，
但后台不认，那几列就填不了。
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
import temu_publish_api as api          # noqa: E402
import temu_publish_build as pb         # noqa: E402
import run_temu_publish as rtp          # noqa: E402

ROOT = Path(r"D:\AI-workplace\TEMU")
DRAFT = 53539186922
TPL = 17595945752424

# SKC 顺序（对应 9SetA..F）→ 标准颜色名
COLORS = [
    ("A", "军绿色"),
    ("B", "藏青色"),
    ("C", "米白色"),
    ("D", "浅棕色"),
    ("E", "黑色"),
    ("F", "灰色"),
]

s = api.TemuSession(61407)
s.mallid = s.get_mallid()
sch = json.loads((ROOT / "data" / "temu-publish" / "schema_BHY.json").read_text(encoding="utf-8"))
tpl_props = ((sch.get("templates") or {}).get("32249") or {}).get("properties") or []
if not tpl_props:
    raise SystemExit("schema 没有 32249 模板，先跑 --stage schema --cat 32249")
pic = rtp.MediaResolver("BHY", None, allow_upload=False)

skcs = []
template_payload = None
for tag, color in COLORS:
    sp = json.loads((ROOT / "out" / ("102105-9Set%s" % tag)
                     / ("spec_102105-9Set%s.json" % tag)).read_text(encoding="utf-8"))
    sp["size_template_id"] = TPL
    sp["color"] = color
    payload, errs, warns = pb.build_draft_save_payload(sp, sch, pic_resolver=pic)
    if errs:
        raise SystemExit("9Set%s 有错：%s" % (tag, errs))
    if template_payload is None:
        template_payload = payload
    skc = payload["productSkcReqs"][0]
    bad = [u for u in skc["previewImgUrls"] if not str(u).startswith("http")]
    if bad:
        raise SystemExit("9Set%s 还有本地图未上传：%s" % (tag, bad[:2]))
    skcs.append(skc)
    spec_name = [x["specName"] for x in skc["mainProductSkuSpecReqs"]]
    print("  %-22s 颜色=%-8s (specId=%s)  图%d SKU%d" % (
        skc["extCode"], spec_name[0] if spec_name else "?",
        (skc["mainProductSkuSpecReqs"][0]["specId"] if skc["mainProductSkuSpecReqs"] else 0),
        len(skc["previewImgUrls"]), len(skc["productSkuReqs"])))

codes = [k["extCode"] for k in skcs]
skus = [x["extCode"] for k in skcs for x in k["productSkuReqs"]]
assert len(set(codes)) == len(codes), "SKC extCode 重复"
assert len(set(skus)) == len(skus), "SKU extCode 重复"
colors = [k["mainProductSkuSpecReqs"][0]["specName"] for k in skcs]
assert len(set(colors)) == len(colors), "颜色重复：%s" % colors
print("唯一性 OK：%d SKC / %d SKU / 颜色 %s" % (len(codes), len(skus), colors))

payload = dict(template_payload)
payload["productDraftId"] = DRAFT
payload["productSkcReqs"] = skcs
# 颜色都是标准值 → 把每个 SKC 的颜色属性并进 productSpecPropertyReqs
seen, prop_reqs = set(), []
for tag, _color in COLORS:
    sp = json.loads((ROOT / "out" / ("102105-9Set%s" % tag)
                     / ("spec_102105-9Set%s.json" % tag)).read_text(encoding="utf-8"))
    sp["size_template_id"] = TPL
    pl, _e, _w = pb.build_draft_save_payload(sp, sch, pic_resolver=pic)
    for p in pl["productSpecPropertyReqs"]:
        if p.get("propName") != "颜色":
            continue
        key = (p["parentSpecId"], p["specId"])
        if key in seen:
            continue
        seen.add(key)
        prop_reqs.append(p)
payload["productSpecPropertyReqs"] = prop_reqs + [
    p for p in payload["productSpecPropertyReqs"] if p.get("propName") != "颜色"]
print("颜色属性条数:", len(prop_reqs), [p["propValue"] for p in prop_reqs])

r = s.draft_save(payload)
print("save:", r.get("success"), json.dumps(r.get("result"), ensure_ascii=False)[:150])

d = s.draft_query(DRAFT)
got = d.get("productSkcList") or []
print("回读 %d 个 SKC：" % len(got))
for k in got:
    print("  %-22s %-8s 图%d SKU%d" % (
        k.get("extCode"),
        [x.get("specName") for x in (k.get("productSkcSpecList") or [])][0],
        len(k.get("previewImgUrls") or []), len(k.get("productSkuList") or [])))
