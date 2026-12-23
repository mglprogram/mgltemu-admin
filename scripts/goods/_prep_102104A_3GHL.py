# -*- coding: utf-8 -*-
"""BEL-102104A-3GHL（3 件套连帽衫）：图库 102104-5SetA 全目录 + 独立 1:1 素材图。

⚠ 图库没有 102104A-3GHL 独立目录，此处借用 102104-5SetA 的黑白基础款图，
   但图内为 5 PACK 宣传图，与 3 件套不一致，结果中已标注待用户确认。
"""
import json
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
from prep_images import fit_to_34  # noqa: E402

SRC = Path(r"D:\together\货号\运动户外\运动户外\图库\102104\102104-5SetA")
OUT = Path(r"D:\AI-workplace\TEMU\out\102104A-3GHL")

ORDER = [
    "e2a6e276-7376-4857-a88f-02ef8a3823d2.jpg",
    "c537a5ab-40d6-4050-a64e-35eaf3500698.jpg",
    "微信图片_20241227174142.jpg",
    "微信图片_20240905170548.jpg",
    "image_3 拷贝.jpg",
    "32323.jpg",
    "HU1H7824=(1)(1) 拷贝(1).jpg",
]


def main():
    img_dir = OUT / "img"
    img_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    for idx, name in enumerate(ORDER, 1):
        p = SRC / name
        if not p.is_file():
            print("  !! 缺图", name, file=sys.stderr)
            continue
        dst = img_dir / ("%02d_%s.jpg" % (idx, Path(name).stem.replace(" ", "_")))
        info = fit_to_34(p, dst)
        info["slot"] = "售卖品体现" if idx == 1 else "图%d" % idx
        rows.append(info)
    (img_dir / "manifest.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print("共 %d 张" % len(rows))

    src = SRC / ORDER[0]
    im = Image.open(src).convert("RGB")
    w, h = im.size
    side = min(w, h)
    l, t = (w - side) // 2, (h - side) // 2
    mat = OUT / "material_1x1.jpg"
    im.crop((l, t, l + side, t + side)).resize((1000, 1000), Image.LANCZOS).save(
        mat, "JPEG", quality=92, optimize=True)
    print("1:1 素材图:", mat, mat.stat().st_size, "bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
