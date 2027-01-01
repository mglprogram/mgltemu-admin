# -*- coding: utf-8 -*-
"""把 4件套 6 复色中 5 色（2C/2H/2B/2BH/2BC）的首图换成 BHY 版主图（Cozy Lounge Set 4 PCS）。

· 旧首图 01_两件套_*_4Pack.jpg 删除，新首图 = 图库 BHY 版主图 fit_to_34 → 01_BHY_*.jpg
· 同步重做该色 material_<code>.jpg（1000x1000 1:1，从新主图中心裁）
· 2HC 没有 BHY 版主图，保留原 01_两件套_6_灰咖_4Pack.jpg
"""
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
from prep_images import fit_to_34  # noqa: E402

SRC = Path(r"D:\together\货号\运动户外\运动户外\图库\207310")
OUT = Path(r"D:\AI-workplace\TEMU\out\207310-40356")

BHY_MAIN = {
    "2C":  ("207310-2C",  "BHY咖啡棕.jpg"),
    "2H":  ("207310-2H",  "BHY浅灰.jpg"),
    "2B":  ("207310-2B",  "BHY.jpg"),
    "2BH": ("207310-2BH", "BHY黑浅灰.jpg"),
    "2BC": ("207310-2BC", "BHY黑咖啡棕.jpg"),
}


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    for code, (folder, name) in BHY_MAIN.items():
        img_dir = OUT / code / "img"
        olds = sorted(img_dir.glob("01_*.jpg"))
        src = SRC / folder / name
        if not src.is_file():
            raise SystemExit("缺图 %s" % src)
        for o in olds:
            o.unlink()
        dst = img_dir / ("01_BHY_%s.jpg" % Path(name).stem)
        info = fit_to_34(src, dst)
        # 1:1 material
        im = Image.open(src).convert("RGB")
        w, h = im.size
        side = min(w, h)
        l, t = (w - side) // 2, (h - side) // 2
        mat = OUT / ("%s_material.jpg" % code)
        im.crop((l, t, l + side, t + side)).resize((1000, 1000), Image.LANCZOS).save(
            mat, "JPEG", quality=92, optimize=True)
        left = sorted(p.name for p in img_dir.glob("*.jpg"))
        print("%-4s main->%s | %d 张 | material %dKB" % (code, dst.name, len(left), mat.stat().st_size // 1024))
    print("2HC 无 BHY 版主图 → 保留原首图")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
