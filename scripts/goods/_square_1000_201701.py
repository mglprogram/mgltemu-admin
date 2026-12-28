# -*- coding: utf-8 -*-
"""把 201701 图库下每张图片改成 1:1、1000x1000（TEMU 轮播图要求：宽高均 >800px）。

规则（与 2B 已有的「束腰1比1-7张」口径一致）：
  · 非正方形的图：白底居中补边到 max(w,h) 正方形，不裁掉任何内容，再缩到 1000x1000
  · 已是正方形的图（2B 的 1600/1785 方图）：直接缩到 1000x1000
  · 保存 JPEG（quality 92 起，必要时降质确保 <=2MB）
  · 原图先备份到 out/201701-originals-backup/，重跑时始终从备份原图重新处理
"""
import json
import shutil
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(r"D:\together\货号\运动户外\运动户外\图库\201701")
BACKUP = Path(r"D:\AI-workplace\TEMU\out\201701-originals-backup")
TARGET = 1000   # 平台要求宽高均「大于」800px，取 1000x1000
MAX_BYTES = 2 * 1024 * 1024
EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


def square_pad(im: Image.Image, size: int) -> Image.Image:
    w, h = im.size
    side = max(w, h)
    canvas = Image.new("RGB", (side, side), (255, 255, 255))
    canvas.paste(im, ((side - w) // 2, (side - h) // 2))
    return canvas.resize((size, size), Image.LANCZOS)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    files = sorted(
        p for p in ROOT.rglob("*")
        if p.is_file() and p.suffix.lower() in EXTS
    )
    if not files:
        print("目录里没有图片: %s" % ROOT, file=sys.stderr)
        return 2
    rows = []
    for p in files:
        rel = p.relative_to(ROOT)
        bak = BACKUP / rel
        if not bak.exists():
            bak.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, bak)
        src = Image.open(bak).convert("RGB")
        sw, sh = src.size
        out = square_pad(src, TARGET)
        for q in (92, 88, 84, 80, 75):
            out.save(p, "JPEG", quality=q, optimize=True)
            if p.stat().st_size <= MAX_BYTES:
                break
        rows.append({
            "src": str(rel),
            "orig_size": [sw, sh],
            "size": [TARGET, TARGET],
            "bytes": p.stat().st_size,
            "quality": q,
        })
        print("%-46s %4dx%-4d -> %dx%d  %dKB  q=%d"
              % (str(rel), sw, sh, TARGET, TARGET, p.stat().st_size // 1024, q))
    manifest = ROOT / "_square1000_manifest.json"
    manifest.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print("共 %d 张，全部 1:1 1000x1000；原始备份: %s" % (len(rows), BACKUP))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
