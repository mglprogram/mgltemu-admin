# -*- coding: utf-8 -*-
"""KLS 207403 女士阳离子运动短裤 5 件套（货号 BK-207403-5SetA）：图片 + 独立 1:1 素材图。

源目录（目录名沿旧称 4SetA，内容实为 5PCS / 5 色）：共 6 张，全干净无品牌字，全传。
  1. 5PCS ... 紫浅灰绿蓝深灰 模特正面.jpg  ← 主图（放第一位）
  2. 5PCS ... 五模特上身排版.jpg
  3. ... 深灰正面 丰满欧美模特.jpg
  4. ... 绿色口袋.jpg
  5. ... 灰色户外.jpg
  6. 9149mbM+XwL._AC_SX569_.jpg
统一 1340x1785 到 out/207403-kls/img/NN_*.jpg。
新 pipeline：material_image 独立 1:1（>=800x800, <=2MB），从主图中心裁 1000x1000。
"""
import json
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
from prep_images import fit_to_34  # noqa: E402

SRC = Path(r"D:\together\货号\运动户外\运动户外\图库\207403\207403-4SetA")
OUT = Path(r"D:\AI-workplace\TEMU\out\207403-kls")

ORDER = [
    "5PCS 女士运动短裤 紫浅灰绿蓝深灰 模特正面.jpg",
    "5PCS 女士运动短裤 五模特上身排版.jpg",
    "女士运动短裤 深灰正面 丰满欧美模特.jpg",
    "女士运动短裤 绿色口袋.jpg",
    "女士运动短裤 灰色户外.jpg",
    "9149mbM+XwL._AC_SX569_.jpg",
]


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    img_dir = OUT / "img"
    img_dir.mkdir(parents=True, exist_ok=True)
    # 清掉上一次的 NN_*.jpg（只清本目录下匹配模式的文件）
    for old in img_dir.glob("[0-9][0-9]_*.jpg"):
        old.unlink()

    # 校验：目录里的全部图片都必须在 ORDER 里（全传、不挑不筛）
    present = sorted(p.name for p in SRC.iterdir()
                     if p.is_file() and p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp", ".bmp"))
    missing_in_order = [n for n in present if n not in ORDER]
    missing_on_disk = [n for n in ORDER if n not in present]
    if missing_in_order or missing_on_disk:
        print("!! 目录与 ORDER 不一致: 未列入=%s 缺文件=%s" % (missing_in_order, missing_on_disk))
        return 2

    rows = []
    for idx, name in enumerate(ORDER, 1):
        p = SRC / name
        dst = img_dir / ("%02d_%s.jpg" % (idx, Path(name).stem.replace(" ", "_")[:50]))
        info = fit_to_34(p, dst)
        info["slot"] = "售卖品体现" if idx == 1 else "图%d" % idx
        info["src_name"] = name
        rows.append(info)
        print("  %2d %-48s %dx%d -> %dx%d %.0fKB q=%s" % (
            idx, name[:48], info["src_size"][0], info["src_size"][1],
            info["width"], info["height"], info["bytes"] / 1024, info["quality"]))
    (img_dir / "manifest.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print("共 %d 张" % len(rows))

    # 独立 1:1 素材图：从主图（原图）中心裁 1000x1000
    src = SRC / ORDER[0]
    im = Image.open(src).convert("RGB")
    w, h = im.size
    side = min(w, h)
    l, t = (w - side) // 2, (h - side) // 2
    mat = OUT / "material_1x1.jpg"
    im.crop((l, t, l + side, t + side)).resize((1000, 1000), Image.LANCZOS).save(
        mat, "JPEG", quality=92, optimize=True)
    mbytes = mat.stat().st_size
    mi = Image.open(mat)
    info = {"path": str(mat), "size": list(mi.size), "bytes": mbytes,
            "src": str(src), "src_size": [w, h], "crop": [l, t, l + side, t + side]}
    (OUT / "material_manifest.json").write_text(
        json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
    print("1:1 素材图:", mat, mi.size, mbytes, "bytes (<=2MB:", mbytes <= 2 * 1024 * 1024, ")")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
