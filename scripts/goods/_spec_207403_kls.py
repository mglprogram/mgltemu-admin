# -*- coding: utf-8 -*-
"""KLS BK-207403-5SetA 女士阳离子运动短裤 5 件套 spec。

  BK-207403-5SetA  $30.99
类目 34661 女士运动短裤（运动与户外用品 > 运动户外服饰 > 女士运动户外服饰 >
                      贴身衣和压缩衣 > 女士运动短裤）
私有尺码表 207403（17596010283574，classId=6）：
  四要素 腰围全围 / 臀围全围 / 裤长 / 裤内长
  S  66/93/34/10    M 71/99/35/10.5   L 76/106/36/11
  XL 85/114/37/11.5 XXL 93/121/38/12
重量 S/M/L/XL/XXL = 600/630/660/690/720 g；颜色 混合色（5 条 5 色，单一 SKC）。
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(r"D:\AI-workplace\TEMU")
OUT = ROOT / "out" / "207403-kls"
SCHEMA = ROOT / "data" / "temu-publish" / "schema_KLS.json"

CAT_ID = 34661
SIZE_TPL = 17596010283574   # 私有尺码表 207403 → 见 size_result.json
PRICE = 30.99
EXT = "BK-207403-5SetA"
COLOR = "混合色"
WEIGHTS = {"S": 600, "M": 630, "L": 660, "XL": 690, "XXL": 720}

ATTRS = {
    "材质": "聚酯纤维(涤纶）",
    "成分": {"聚酯纤维(涤纶)Polyester": 95, "氨纶Elastane": 5},
    "风格": "运动",
    "护理说明": "可机洗且不可干洗",
    "类型": "短裤型",
    "图案": "纯色",
    "是否透明": "否",
    "面料": "高弹",
    "细节": "口袋",
    "印花类型": "无印花",
    "织造方式": "针织(含钩织、毛织面料)",
    "面料纹理1": "光面",
    "面料纹理2": "光面",
    "里料纹理": "无里料/无内衬",
    "面料克重1（g/m²)": "180",
    "面料克重2（g/m²)": "180",
    "里料克重（g/m²)": "180",
    "基布成分": "聚酯纤维(涤纶）",
    "是否含PFAS物质": "否",
    "款式来源": "打版款",
    "内里是否加绒": "否",
}

TITLE = ("5 Pcs Women's Athletic Shorts High Waisted Quick Dry Workout Running "
         "Shorts with Pockets Drawstring Casual Lounge Sweat Shorts")


def check_schema(sch: dict) -> list[str]:
    """键名/可选值精确对照 schema_KLS.json 的 34661 模板。"""
    tpl = (sch.get("templates") or {}).get(str(CAT_ID)) or {}
    props = {p["name"]: p for p in (tpl.get("properties") or [])}
    errs = []
    for k, v in ATTRS.items():
        p = props.get(k)
        if p is None:
            cand = [n for n in props if k[:3] in n or k[-4:] in n]
            errs.append("模板无属性键 %r（相近: %s）" % (k, cand))
            continue
        vals = [x.get("value") for x in (p.get("values") or [])]
        if k == "成分":
            for ck, cv in v.items():
                if ck not in vals:
                    errs.append("成分值不在模板: %r" % ck)
                if not isinstance(cv, (int, float)) or cv <= 0:
                    errs.append("成分值非法: %s=%r" % (ck, cv))
            if sum(v.values()) != 100:
                errs.append("成分合计 != 100: %s" % sum(v.values()))
        elif vals:  # 枚举
            if isinstance(v, dict):
                for vk in v:
                    if vk not in vals:
                        errs.append("%s 值不在模板: %r" % (k, vk))
            elif str(v) not in [str(x) for x in vals]:
                errs.append("%s 值不在模板: %r" % (k, v))
        else:  # 数值输入项
            try:
                float(str(v))
            except Exception:
                errs.append("%s 应为数值: %r" % (k, v))
    # 必填是否覆盖（颜色/尺码走顶层 color + sizes，不在 attributes 里）
    for p in tpl.get("properties") or []:
        if p.get("required") and p.get("name") not in ATTRS and p.get("name") not in ("颜色", "尺码"):
            errs.append("缺必填属性: %s" % p.get("name"))
    return errs


def main() -> int:
    sch = json.loads(SCHEMA.read_text(encoding="utf-8"))
    errs = check_schema(sch)
    if errs:
        print("属性与 schema 不符:")
        for e in errs:
            print("  ✗", e)
        return 2

    imgs = sorted((OUT / "img").glob("[0-9][0-9]_*.jpg"))
    if len(imgs) != 6:
        raise SystemExit("图片数不是 6: %d（先跑 _prep_207403_kls.py）" % len(imgs))
    mat = OUT / "material_1x1.jpg"
    if not mat.is_file():
        raise SystemExit("缺 1:1 素材图 %s" % mat)

    sz = json.loads((OUT / "size_result.json").read_text(encoding="utf-8"))
    if int(sz.get("businessId") or 0) != SIZE_TPL or not sz.get("match_expected"):
        raise SystemExit("size_result.json 的 businessId 与 spec 不符或未通过回读: %r" % sz.get("businessId"))

    sp = {
        "cat_id": CAT_ID,
        "sites": ["美国站"],
        "warehouses": ["恒信加州3", "加州3仓"],
        "title": TITLE,
        "title_en": TITLE,
        "material_image": str(mat).replace("\\", "/"),
        "freight_template_id": "HFT-17641354508533933163",
        "shipment_limit_hours": 48,
        "origin": {"countryShortName": "CN", "region2Id": 43000000000006},
        "attributes": ATTRS,
        "size_template_id": SIZE_TPL,
        "ext_code": EXT,
        "color": COLOR,
        "images": [str(p).replace("\\", "/") for p in imgs],
        "default_volume_cm": [30, 25, 4],
        "sizes": {
            s: {
                "ext_code": "%s-%s" % (EXT, s),
                "price_usd": PRICE,
                "weight_g": w,
                "stock": 0,
            } for s, w in WEIGHTS.items()
        },
    }
    p = OUT / ("spec_%s.json" % EXT)
    p.write_text(json.dumps(sp, ensure_ascii=False, indent=2), encoding="utf-8")
    print("写出:", p)
    print("  cat=%s | 图像 %d + 1:1素材 | 尺码表 %s | $%.2f | %s" % (
        CAT_ID, len(imgs), SIZE_TPL, PRICE, WEIGHTS))
    print("  title(%d): %s" % (len(TITLE), TITLE))
    print("  属性 %d 项（含成分 %s）" % (len(ATTRS), ATTRS["成分"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
