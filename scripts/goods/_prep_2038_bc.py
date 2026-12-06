# -*- coding: utf-8 -*-
"""2038 新增两个复色（8SetB / 8SetC）图片准备。

  8SetB：有专属色卡 `2038-左粉模特_右8件套_枣红改粉.jpg`
  8SetC：**没有专属色卡**，只有 6 张共用图（用户 2026-12-06 确认直接用）
          → 主图用共用图的第一张（GB0A8713 真人正面）

图位顺序与 8SetA 一致：售卖品体现 → 真人正面 → 背面 → 卖点 → 多角度 → 场景
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
from prep_images import fit_to_34  # noqa: E402

SRC = Path(r"D:\together\货号\运动户外\运动户外\图库\2038")
OUT = Path(r"D:\AI-workplace\TEMU\out\2038-8SetA")

#: 共用图（除专属色卡外都一样）
COMMON = [
    ("GB0A8713 拷贝.jpg", "真人正面"),
    ("GB0A8719 拷贝.jpg", "真人背面"),
    ("image_2(1)(1).jpg", "卖点-upside支持"),
    ("image_3(2).jpg", "卖点-4way弹力"),
    ("image_5(2).jpg", "多角度展示"),
    ("image_6(1)(2).jpg", "场景"),
]

#: 复色 → 专属色卡文件名（None 表示无专属，用共用图第一张当主图）
MAIN = {
    "8SetB": "2038-左粉模特_右8件套_枣红改粉.jpg",
    "8SetC": None,
}


def main() -> int:
    for code, main_name in MAIN.items():
        src_dir = SRC / ("2038-%s" % code)
        out_dir = OUT / code / "img"
        out_dir.mkdir(parents=True, exist_ok=True)
        rows = []
        idx = 1

        if main_name:
            p = src_dir / main_name
            if not p.is_file():
                print("  !! 缺主图 %s" % p, file=sys.stderr)
                continue
            dst = out_dir / ("%02d_%s.jpg" % (idx, p.stem))
            info = fit_to_34(p, dst)
            info["slot"] = "售卖品体现"
            rows.append(info)
            idx += 1

        for name, slot in COMMON:
            p = src_dir / name
            if not p.is_file():
                print("  !! 缺图 %s" % p, file=sys.stderr)
                continue
            dst = out_dir / ("%02d_%s.jpg" % (idx, p.stem))
            info = fit_to_34(p, dst)
            info["slot"] = slot
            rows.append(info)
            idx += 1

        (out_dir / "manifest.json").write_text(
            json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
        print("%-6s %d 张 | %s" % (code, len(rows),
                                   ", ".join(r["slot"] for r in rows)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
