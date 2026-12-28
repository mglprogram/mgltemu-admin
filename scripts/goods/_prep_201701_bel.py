# -*- coding: utf-8 -*-
"""BEL 201701-1B / 201701-2B：每个货号 6 张图统一 3:4 / 1340x1785 + 独立 1:1 素材图。

用户 2026-12-28 明确「全传」：6 张图全部使用（含 HOPLYNN 品牌字与功效文案，不筛）。
主图 1B 用 201701-1B/a7469d0474087785e9cc9c380bd5c7d4.jpg（单件）；
主图 2B 用 201701-2B/a7469d0474087785e9cc9c380bd5c7d4.jpg（2PCS）。
素材图从主图中心裁 1000x1000 正方形（>=800x800, <=2MB），写入 spec.material_image。
"""
import json
import sys
from pathlib import Path

from PIL import Image

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
from prep_images import fit_to_34  # noqa: E402

SRC = Path(r"D:\together\货号\运动户外\运动户外\图库\201701")
OUT_BASE = Path(r"D:\AI-workplace\TEMU\out")
MAIN = "a7469d0474087785e9cc9c380bd5c7d4.jpg"
ORDER = [
    MAIN,
    "201707B 模特图1.jpg",
    "201707B 模特图3.jpg",
    "6ad1dafd292da13db5b4dd1364d60e32.jpg",
    "883629ed4361da644bf0d699cd1ff2b1.jpg",
    "束腰模特图 HOPLYNN logo.jpg",
]


def main() -> int:
    for tag, spu in (("201701-1B", "bel-201701-1b"), ("201701-2B", "bel-201701-2b")):
        out = OUT_BASE / spu
        img_dir = out / "img"
        img_dir.mkdir(parents=True, exist_ok=True)
        for old in img_dir.glob("*.jpg"):
            old.unlink()
        rows = []
        for idx, name in enumerate(ORDER, 1):
            p = SRC / tag / name
            if not p.is_file():
                raise SystemExit("缺图: %s" % p)
            dst = img_dir / ("%02d_%s.jpg" % (idx, Path(name).stem.replace(" ", "_")[:45]))
            info = fit_to_34(p, dst)
            info["slot"] = "售卖品体现" if idx == 1 else "图%d" % idx
            rows.append(info)
            print("%s %02d %-46s %sx%s -> %d KB"
                  % (tag, idx, name, info["src_size"][0], info["src_size"][1], info["bytes"] // 1024))
        (img_dir / "manifest.json").write_text(
            json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")

        im = Image.open(SRC / tag / MAIN).convert("RGB")
        w, h = im.size
        side = min(w, h)
        l, t = (w - side) // 2, (h - side) // 2
        mat = out / "material_1x1.jpg"
        im.crop((l, t, l + side, t + side)).resize((1000, 1000), Image.LANCZOS).save(
            mat, "JPEG", quality=92, optimize=True)
        print("  1:1 素材图:", mat, mat.stat().st_size, "bytes", Image.open(mat).size)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
