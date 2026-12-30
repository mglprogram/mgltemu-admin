# -*- coding: utf-8 -*-
"""BEL 207403-5SetA 女士阳离子运动短裤 5 件套：图片统一 3:4 + 独立 1:1 素材图。

源目录 D:\\together\\货号\\运动户外\\运动户外\\图库\\207403\\207403-4SetA
（目录名沿用 4SetA，实物/素材是 5PCS 5 色：紫/浅灰/绿/蓝/深灰；6 张全干净全传）。
顺序：主图 = 「5PCS ... 紫浅灰绿蓝深灰 模特正面.jpg」排第一；其余按用户给定顺序。
输出：out\\207403-bel\\img\\NN_*.jpg，统一 1340x1785（prep_images.fit_to_34）。
素材图：out\\207403-bel\\material_1x1.jpg —— 从主图中心裁 1000x1000（>=800x800, <=2MB）。
"""
import json
import sys
from pathlib import Path

from PIL import Image

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
from prep_images import fit_to_34  # noqa: E402

SRC = Path(r"D:\together\货号\运动户外\运动户外\图库\207403\207403-4SetA")
OUT = Path(r"D:\AI-workplace\TEMU\out\207403-bel")

ORDER = [
    ("5PCS 女士运动短裤 紫浅灰绿蓝深灰 模特正面.jpg", "01_main_5colors_model.jpg"),
    ("5PCS 女士运动短裤 五模特上身排版.jpg", "02_five_models_layout.jpg"),
    ("女士运动短裤 深灰正面 丰满欧美模特.jpg", "03_darkgray_curvy_model.jpg"),
    ("女士运动短裤 绿色口袋.jpg", "04_green_pocket.jpg"),
    ("女士运动短裤 灰色户外.jpg", "05_gray_outdoor.jpg"),
    ("9149mbM+XwL._AC_SX569_.jpg", "06_amazon_9149mbM_XwL.jpg"),
]
MAT_SIDE = 1000


def main() -> int:
    img_dir = OUT / "img"
    img_dir.mkdir(parents=True, exist_ok=True)
    # 清掉旧产出，保证每次都是从本地源图重新生成
    for old in img_dir.glob("*.jpg"):
        old.unlink()

    src_names = sorted(p.name for p in SRC.iterdir() if p.is_file())
    expected = sorted(n for n, _ in ORDER)
    if src_names != expected:
        raise SystemExit("源目录文件与预期不一致:\n  got=%s\n  want=%s" % (src_names, expected))

    rows = []
    for idx, (name, dstname) in enumerate(ORDER, 1):
        p = SRC / name
        dst = img_dir / dstname
        info = fit_to_34(p, dst)
        info["slot"] = "售卖品体现" if idx == 1 else "图%d" % idx
        with Image.open(dst) as chk:
            if chk.size != (1340, 1785):
                raise SystemExit("输出尺寸不对: %s %s" % (dst.name, chk.size))
        if info["bytes"] > 2 * 1024 * 1024:
            raise SystemExit("输出超 2MB: %s %d" % (dst.name, info["bytes"]))
        rows.append(info)
        print("%02d %-34s %sx%s -> %sx%s  %.1f KB q=%s"
              % (idx, name, info["src_size"][0], info["src_size"][1],
                 info["width"], info["height"], info["bytes"] / 1024.0, info["quality"]))
    (img_dir / "manifest.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print("共 %d 张 -> %s" % (len(rows), img_dir))

    # 独立 1:1 素材图：主图中心裁 1000x1000（原像素，不缩放）
    im = Image.open(SRC / ORDER[0][0]).convert("RGB")
    w, h = im.size
    if w < MAT_SIDE or h < MAT_SIDE:
        raise SystemExit("主图小于 1000x1000: %dx%d" % (w, h))
    left, top = (w - MAT_SIDE) // 2, (h - MAT_SIDE) // 2
    box = (left, top, left + MAT_SIDE, top + MAT_SIDE)
    mat = OUT / "material_1x1.jpg"
    im.crop(box).save(mat, "JPEG", quality=92, optimize=True)
    msz = mat.stat().st_size
    with Image.open(mat) as m2:
        msize2 = m2.size
    print("1:1 素材图: %s %s  %d bytes (%.1f KB)  crop=%s of %dx%d"
          % (mat, msize2, msz, msz / 1024.0, list(box), w, h))
    if msize2[0] != msize2[1] or msize2[0] < 800 or msz > 2 * 1024 * 1024:
        raise SystemExit("material_1x1 不合格")
    (OUT / "material_manifest.json").write_text(json.dumps({
        "src": str(SRC / ORDER[0][0]), "out": str(mat), "src_size": [w, h],
        "crop_box": list(box), "size": list(msize2), "bytes": msz,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
