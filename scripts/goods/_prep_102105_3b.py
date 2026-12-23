# -*- coding: utf-8 -*-
"""BHY 102105-3BHL / 3BGR 图片准备（3:4 / 1340x1785 + 独立 1:1 素材图）。

新 pipeline 要求 material_image 必须独立 1:1（>=800x800, <=2MB）。
从各 SKC 主图裁 1000x1000 正方形素材图。

⚠ 跳过含 TELALEO / UPF / SPF / wind 宣称的图片
  （`102105-通用3_去logo_v1.png`、`BS.jpg`、`102105-通用_三块*_去品牌*.jpg`）。
"""
import json
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
from prep_images import fit_to_34  # noqa: E402

SRC = Path(r"D:\together\货号\运动户外\运动户外\图库\102105")
OUT = Path(r"D:\AI-workplace\TEMU\out\102105-3b")

#: 复色 → (专属主图, [其余干净图])
PLAN = {
    "3BHL": (
        "3BHL.jpg",
        ["通用-1.jpg", "通用-2.jpg", "通用-5.jpg"],
    ),
    "3BGR": (
        "3C-1_军绿酒红黑.jpg",
        ["102105-通用2_军绿_v2.jpg", "通用-1.jpg", "通用-5.jpg"],
    ),
}


def make_square(src: Path, dst: Path) -> None:
    im = Image.open(src).convert("RGB")
    w, h = im.size
    side = min(w, h)
    l, t = (w - side) // 2, (h - side) // 2
    im.crop((l, t, l + side, t + side)).resize((1000, 1000), Image.LANCZOS).save(
        dst, "JPEG", quality=90, optimize=True)


def main() -> int:
    for code, (main_name, rest) in PLAN.items():
        base = SRC / ("102105-%s" % code)
        out_dir = OUT / code / "img"
        out_dir.mkdir(parents=True, exist_ok=True)
        rows = []
        for idx, name in enumerate([main_name] + rest, 1):
            p = base / name
            if not p.is_file():
                print("  !! 缺图 %s/%s" % (code, name), file=sys.stderr)
                continue
            dst = out_dir / ("%02d_%s.jpg" % (idx, p.stem.replace(" ", "_")))
            info = fit_to_34(p, dst)
            info["slot"] = "售卖品体现" if idx == 1 else "图%d" % idx
            rows.append(info)
        (out_dir / "manifest.json").write_text(
            json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
        mat = OUT / code / "material_1x1.jpg"
        make_square(base / main_name, mat)
        print("%-5s %d 张 | 1:1 素材图 %s (%d bytes)" % (
            code, len(rows), mat.name, mat.stat().st_size))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
