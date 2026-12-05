# -*- coding: utf-8 -*-
"""203311 孕妇运动短袖 8 件套图片准备（3:4 / 1340x1785）。

图位顺序：售卖品体现（8件套）→ 真人 → 平铺 → 卖点 → 细节
⚠ `3.jpg` 右下有一条白边（原图带裁切残边），需要裁掉右侧约 4%。
"""
import json
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")

SRC = Path(r"D:\together\货号\运动户外\运动户外\图库\203311\203311-8SetA")
OUT = Path(r"D:\AI-workplace\TEMU\out\203311-8SetA\img")
TARGET_W, TARGET_H, MAX_BYTES = 1340, 1785, 2 * 1024 * 1024

#: (源文件名, 图位, 右侧裁掉比例)
ORDER = [
    ("1.jpg", "售卖品体现", 0.0),
    ("4 拷贝.jpg", "真人正面", 0.0),
    ("3.jpg", "平铺-正面", 0.045),      # 右侧白边裁掉
    ("7 拷贝.jpg", "卖点细节", 0.0),
    ("2.jpg", "补充", 0.0),
    ("6.png", "补充2", 0.0),
]


def fit_34(src: Path, dst: Path, crop_right: float = 0.0) -> dict:
    im = Image.open(src)
    if im.mode != "RGB":
        im = im.convert("RGB")
    if crop_right > 0:
        w, h = im.size
        im = im.crop((0, 0, int(w * (1 - crop_right)), h))
    w, h = im.size
    scale = max(TARGET_W / w, TARGET_H / h)
    nw, nh = int(round(w * scale)), int(round(h * scale))
    im = im.resize((nw, nh), Image.LANCZOS)
    left, top = (nw - TARGET_W) // 2, (nh - TARGET_H) // 2
    out = im.crop((left, top, left + TARGET_W, top + TARGET_H))
    dst.parent.mkdir(parents=True, exist_ok=True)
    for q in (92, 88, 84, 80, 75):
        out.save(dst, "JPEG", quality=q, optimize=True)
        if dst.stat().st_size <= MAX_BYTES:
            break
    return {"src": str(src), "out": str(dst), "quality": q,
            "bytes": dst.stat().st_size}


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    for idx, (name, slot, crop) in enumerate(ORDER, 1):
        p = SRC / name
        if not p.is_file():
            print("  !! 缺图 %s" % name, file=sys.stderr)
            continue
        dst = OUT / ("%02d_%s.jpg" % (idx, p.stem))
        info = fit_34(p, dst, crop)
        info["slot"] = slot
        rows.append(info)
    (OUT / "manifest.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print("共 %d 张 | %s" % (len(rows), ", ".join(r["slot"] for r in rows)))
    for r in rows:
        print("  ", Path(r["out"]).name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
