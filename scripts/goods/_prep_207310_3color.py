# -*- coding: utf-8 -*-
"""按 TEMU 编辑页「图位顺序」处理 207310 三个复色的图片。

图位顺序（用户 2026-12-03 截图口径）：
  售卖品体现 → 材质效果 → 版型效果 → 细节特写 → 工艺特写

每张图源目录里的**实际内容**已人工辨认，这里按语义写死顺序，
不依赖文件名排序（字典序会把细节图排到第一位）。
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, r"D:\AI-workplace\TEMU\scripts\goods")
from prep_images import fit_to_34  # noqa: E402

SRC_ROOT = Path(r"D:\together\货号\运动户外\运动户外\图库\207310")
OUT_ROOT = Path(r"D:\AI-workplace\TEMU\out\207310-3color")

#: 复色 → [(源文件名, 图位标签)]
PLAN: dict[str, list[tuple[str, str]]] = {
    "2HC": [
        ("62b0d085-a9e0-4034-9bfb-50755408488c.png", "售卖品体现"),   # 灰模特站姿全身
        ("bc08908d-f1d0-46db-a8af-7c4baaae4868.jpg", "材质效果"),     # 灰面料螺旋特写
        ("条纹套_椅子_灰_v1.png", "版型效果"),                          # 灰坐姿，看到裤型
        ("02_口袋细节.png", "细节特写"),                                # 侧口袋+卡袋
        ("条纹套_背面_咖啡_v1.png", "工艺特写"),                        # 背面走线
        ("粉套_站姿_咖啡_v1.png", "补充-咖色上身"),
    ],
    "2BC": [
        ("两件套_黑咖_色卡v5.jpg", "售卖品体现"),                       # 黑+咖双色版式
        ("06_面料特写.png", "材质效果"),                                # 咖色面料螺旋
        ("粉套_坐姿_黑_v1.png", "版型效果"),                            # 黑坐姿
        ("02_口袋细节.png", "细节特写"),                                # 侧口袋+卡袋
        ("粉套_背面_黑_v1.png", "工艺特写"),                            # 黑背面
        ("粉套_站姿_咖啡_v1.png", "补充-咖色上身"),
        ("条纹套_背面_咖啡_v1.png", "补充-咖色背面"),
    ],
    "2BH": [
        ("两件套_黑白灰_版式_v2.png", "售卖品体现"),                    # 黑+灰双色版式
        ("bc08908d-f1d0-46db-a8af-7c4baaae4868.jpg", "材质效果"),      # 灰面料螺旋
        ("条纹套_椅子_灰_v1.png", "版型效果"),                          # 灰坐姿
        ("02_口袋细节.png", "细节特写"),                                # 侧口袋+卡袋
        ("粉套_背面_黑_v1.png", "工艺特写"),                            # 黑背面
        ("粉套_坐姿_黑_v1.png", "补充-黑色上身"),
        ("62b0d085-a9e0-4034-9bfb-50755408488c.png", "补充-灰色上身"),
    ],
}


def main() -> int:
    out_all: dict[str, list[dict]] = {}
    for color, items in PLAN.items():
        src_dir = SRC_ROOT / ("207310-%s" % color)
        out_dir = OUT_ROOT / color / "img"
        if not src_dir.is_dir():
            print("源目录不存在: %s" % src_dir, file=sys.stderr)
            return 2
        rows: list[dict] = []
        for idx, (name, slot) in enumerate(items, 1):
            src = src_dir / name
            if not src.is_file():
                print("  !! 缺图 %s / %s" % (color, name), file=sys.stderr)
                continue
            dst = out_dir / ("%02d_%s.jpg" % (idx, src.stem))
            info = fit_to_34(src, dst)
            info["slot"] = slot
            info["order"] = idx
            rows.append(info)
            print("  %s %02d %-14s %-46s -> %s (%d KB)"
                  % (color, idx, slot, name, dst.name, info["bytes"] // 1024))
        out_all[color] = rows
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "manifest.json").write_text(
            json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
        print("  %s 共 %d 张\n" % (color, len(rows)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
