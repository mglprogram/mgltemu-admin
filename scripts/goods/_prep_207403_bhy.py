# -*- coding: utf-8 -*-
"""BHY 207403-5SetA 女士阳离子运动短裤 5 件套：图片预处理 + 独立 1:1 素材图。

源目录：D:\\together\\货号\\运动户外\\运动户外\\图库\\207403\\207403-4SetA
（目录名是 4SetA 但内容为 5PCS / 5 色，全部 6 张无品牌字、全传）
顺序（主图第一）：
  1. 5PCS 女士运动短裤 紫浅灰绿蓝深灰 模特正面.jpg  ← 主图
  2. 5PCS 女士运动短裤 五模特上身排版.jpg
  3. 女士运动短裤 深灰正面 丰满欧美模特.jpg
  4. 女士运动短裤 绿色口袋.jpg
  5. 女士运动短裤 灰色户外.jpg
  6. 9149mbM+XwL._AC_SX569_.jpg
统一用 prep_images.fit_to_34 → 1340x1785、<=2MB，落 out\\207403-bhy\\img\\NN_*.jpg
另从主图中心裁 1000x1000 存 out\\207403-bhy\\material_1x1.jpg（>=800x800、<=2MB）。
"""
import json
import sys
from pathlib import Path

from PIL import Image

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
from prep_images import fit_to_34  # noqa: E402

SRC = Path(r"D:\together\货号\运动户外\运动户外\图库\207403\207403-4SetA")
OUT = Path(r"D:\AI-workplace\TEMU\out\207403-bhy")

ORDER = [
    "5PCS 女士运动短裤 紫浅灰绿蓝深灰 模特正面.jpg",
    "5PCS 女士运动短裤 五模特上身排版.jpg",
    "女士运动短裤 深灰正面 丰满欧美模特.jpg",
    "女士运动短裤 绿色口袋.jpg",
    "女士运动短裤 灰色户外.jpg",
    "9149mbM+XwL._AC_SX569_.jpg",
]

# 输出用简短 ASCII 名，便于核对/引用；顺序即 ORDER 顺序
OUT_STEMS = [
    "main_5color_model_front",
    "five_models_layout",
    "charcoal_curvy_model",
    "green_pocket_detail",
    "grey_outdoor",
    "extra_product_shot",
]


def main() -> int:
    img_dir = OUT / "img"
    img_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    for idx, name in enumerate(ORDER, 1):
        p = SRC / name
        if not p.is_file():
            raise SystemExit("缺图: %s" % p)
        dst = img_dir / ("%02d_%s.jpg" % (idx, OUT_STEMS[idx - 1]))
        info = fit_to_34(p, dst)
        rows.append(info)
        w, h = info["width"], info["height"]
        ok = (w == 1340 and h == 1785 and info["bytes"] <= 2 * 1024 * 1024)
        print("  %d %-44s %sx%s -> %sx%s %d KB %s" % (
            idx, name[:44], info["src_size"][0], info["src_size"][1],
            w, h, info["bytes"] // 1024, "OK" if ok else "FAIL"))
        if not ok:
            return 2
    (img_dir / "manifest.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print("共 %d 张 → %s" % (len(rows), img_dir))

    # 独立 1:1 素材图：主图中心正方形（1340x1340）再缩到 1000x1000
    src = SRC / ORDER[0]
    im = Image.open(src).convert("RGB")
    w, h = im.size
    side = min(w, h)
    left, top = (w - side) // 2, (h - side) // 2
    out = im.crop((left, top, left + side, top + side)).resize((1000, 1000), Image.LANCZOS)
    mat = OUT / "material_1x1.jpg"
    for q in (92, 88, 84, 80, 75):
        out.save(mat, "JPEG", quality=q, optimize=True)
        if mat.stat().st_size <= 2 * 1024 * 1024:
            break
    with Image.open(mat) as chk:
        mw, mh = chk.size
    msize = mat.stat().st_size
    print("1:1 素材图: %s %dx%d %d bytes (%.0f KB)" % (mat, mw, mh, msize, msize / 1024))
    mat_ok = (mw == mh == 1000 and msize <= 2 * 1024 * 1024)
    info = {"file": str(mat), "width": mw, "height": mh, "bytes": msize,
            "crop_from": str(src), "crop_box": [left, top, left + side, top + side],
            "ok": mat_ok}
    (OUT / "material_1x1_info.json").write_text(
        json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
    if not mat_ok:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
