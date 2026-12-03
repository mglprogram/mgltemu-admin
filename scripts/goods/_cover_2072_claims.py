# -*- coding: utf-8 -*-
"""自动检测 2072 图上「徽章/卡片」区域并遮盖（不靠目测猜坐标）。

思路：
  · 徽章和卡片都是**明显深色或彩色**的块，背景接近纯白；
  · 在左上/右上两个候选区里扫，找出非背景像素的外接框；
  · 外接框外扩 2% 后填背景色。

这样 5人/10人/网球海报三张不管元素位置略有差异都能盖准。
"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw

sys.stdout.reconfigure(encoding="utf-8")

SRC = Path(r"D:\together\货号\运动户外\运动户外\图库\2072")
OUT = Path(r"D:\AI-workplace\TEMU\out\2072-cover")

TARGETS = [
    ("2072-5SetA", "五人短袖_白蓝互换加标识_v2.jpg"),
    ("2072-10SetA", "十人短袖_10PCS角标_v3.jpg"),
    ("2072-5SetA", "网球海报_去标英文版_v2.jpg"),
]

#: 固定遮盖矩形（整图比例）。坐标由逐行扫描实测：
#:   徽章（图标 + QUICK DRY & BREATHABLE + 7A ANTIBACTERIAL）
#:     实际内容 x 0.05~0.15、y 0.080~0.272，框取 0.018~0.175 / 0.045~0.300
#:   冰感卡片 x 0.80~0.99、y 0.06~0.30，框取 0.775~1.000 / 0.040~0.315
#: ⚠ 不用「自动检测非背景像素」：10人图后排模特的头伸进了左上区域，
#:   检测会把半个头框进去并被抹掉（已实测踩到）。
FIXED_BOXES = [
    (0.018, 0.045, 0.175, 0.300),   # 左上徽章
    (0.775, 0.040, 1.000, 0.315),   # 右上冰感卡片
]

#: 网球海报构图不同（人物更高、元素更靠下），单独一套框。
#: 实测 7A ANTIBACTERIAL 落到 y 0.30~0.34，故左上框下沿放到 0.360。
BOXES_TENNIS = [
    (0.018, 0.045, 0.240, 0.360),   # 左上徽章（更宽更高）
    (0.775, 0.040, 1.000, 0.330),   # 右上冰感卡片
]

#: 判定「非背景」的阈值：任一通道低于它就算有内容
DARK = 205


def bg_color(im: Image.Image) -> tuple[int, int, int]:
    """取图片最顶上一行的中位数当背景色。"""
    w, _ = im.size
    px = [im.getpixel((x, 3)) for x in range(0, w, 7)]
    med = lambda i: sorted(p[i] for p in px)[len(px) // 2]  # noqa: E731
    return (med(0), med(1), med(2))


def bbox_in(im: Image.Image, rect: tuple[float, float, float, float],
            bg: tuple[int, int, int]) -> tuple[int, int, int, int] | None:
    """在 rect 区域内找非背景像素的外接框。"""
    w, h = im.size
    l, t, r, b = (int(w * rect[0]), int(h * rect[1]), int(w * rect[2]), int(h * rect[3]))
    px = im.load()
    minx, miny, maxx, maxy = l + r, t + b, -1, -1
    step = 2
    for y in range(t, b, step):
        for x in range(l, r, step):
            p = px[x, y]
            if abs(p[0] - bg[0]) > 26 or abs(p[1] - bg[1]) > 26 or abs(p[2] - bg[2]) > 26:
                if x < minx:
                    minx = x
                if x > maxx:
                    maxx = x
                if y < miny:
                    miny = y
                if y > maxy:
                    maxy = y
    if maxx < 0:
        return None
    return (minx, miny, maxx, maxy)


def main() -> int:
    for folder, name in TARGETS:
        src = SRC / folder / name
        if not src.is_file():
            print("!! 缺图:", src, file=sys.stderr)
            continue
        im = Image.open(src).convert("RGB")
        w, h = im.size
        bg = bg_color(im)
        draw = ImageDraw.Draw(im)
        boxes = BOXES_TENNIS if "网球" in name else FIXED_BOXES
        for rl, rt, rr, rb in boxes:
            l, t = int(w * rl), int(h * rt)
            r, b = int(w * rr), int(h * rb)
            draw.rectangle([l, t, r, b], fill=bg)
            print("  %-12s 盖 (%.3f,%.3f)-(%.3f,%.3f)"
                  % (name[:12], l / w, t / h, r / w, b / h))
        OUT.mkdir(parents=True, exist_ok=True)
        dst = OUT / ("%s__%s" % (folder, name.rsplit(".", 1)[0] + ".jpg"))
        im.save(dst, "JPEG", quality=94, optimize=True)
        print("%-12s %-34s -> %s" % (folder, name, dst.name))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
