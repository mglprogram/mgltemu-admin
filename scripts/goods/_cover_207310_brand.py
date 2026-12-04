# -*- coding: utf-8 -*-
"""抹掉 207310 四张主色卡上的品牌词「Dalavch Lounge」（用户 2026-12-04 确认）。

坐标由逐行扫描实测（1728x2304）：
  第一行 "Dalavch Lounge"       y 0.083~0.107  x 0.48~0.81
  第二行 "Womens Two-Piece Set" y 0.121~0.144  x 0.48~0.955
两块都按整块背景色填充，各边留 1.5% 余量。

⚠ 只抹品牌词，第二行 "Womens Two-Piece Set" 也一并抹掉：
   它是同一句商品描述，留着反而让"缺了开头"更怪。
"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw

sys.stdout.reconfigure(encoding="utf-8")

SRC = Path(r"D:\together\货号\运动户外\运动户外\图库\207310")
OUT = Path(r"D:\AI-workplace\TEMU\out\207310-cover")

TARGETS = [
    ("207310-2B",  "两件套_全黑_色卡v6.jpg"),
    ("207310-2BH", "两件套_黑白灰_版式_v2.png"),
    ("207310-2C",  "两件套_全咖_版式_v8.png"),
    ("207310-2H",  "两件套_全灰_版式_v7.png"),
]

#: (left, top, right, bottom) 整图比例，已含余量
#: ⚠ 第二行 "Womens Two-Piece Set" 的 "Set" 一直延伸到 x≈0.955，
#:   第一版只盖到 0.975 却仍露出，是因为顶边从 0.112 起、把 "Set" 的
#:   上沿切掉了。这里把第二行顶边提前到 0.105、右边推到 0.985。
BOXES = [
    (0.465, 0.070, 0.835, 0.116),   # Dalavch Lounge
    (0.465, 0.105, 0.990, 0.158),   # Womens Two-Piece Set（含末尾 Set）
]


def bg_color(im: Image.Image) -> tuple[int, int, int]:
    w, _ = im.size
    px = [im.getpixel((x, 4)) for x in range(0, w, 7)]
    med = lambda i: sorted(p[i] for p in px)[len(px) // 2]  # noqa: E731
    return (med(0), med(1), med(2))


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    for folder, name in TARGETS:
        src = SRC / folder / name
        if not src.is_file():
            print("!! 缺图:", src, file=sys.stderr)
            continue
        im = Image.open(src).convert("RGB")
        w, h = im.size
        bg = bg_color(im)
        d = ImageDraw.Draw(im)
        for l, t, r, b in BOXES:
            d.rectangle([int(w * l), int(h * t), int(w * r), int(h * b)], fill=bg)
        dst = OUT / ("%s__%s" % (folder, name.rsplit(".", 1)[0] + ".jpg"))
        im.save(dst, "JPEG", quality=94, optimize=True)
        print("%-12s %-28s -> %s (bg %s)" % (folder, name, dst.name, bg))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
