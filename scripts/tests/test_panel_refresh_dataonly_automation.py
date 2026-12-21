# -*- coding: utf-8 -*-
"""钉住「data-only 发布必须刷新 automation.json」——2026-12-21 面板刷新 rc=2 死循环。

事故：AutomationPanel-Refresh 07:55 rc=2，日志「--build（数据不新鲜 automation.json
已 69 分钟未更新）→ build_presale_data.py timed out after 900 seconds」。

本质（死循环）：
  panel_refresh._data_is_fresh() 用 automation.json / goods.json 判新鲜度；
  但 automation.json 只在 --build 时刷新（build_data → build_automation_data.py），
  data-only 从不刷新它 ⇒ 它永远 >60min ⇒ 每次都强制 --build ⇒
  build_presale_data.py 抢紫鸟窗口卡 900s ⇒ rc=2（且 automation.json 依旧旧）。

修法：publish_admin 的 --data-only 分支每次都跑 AUTO_SCRIPT 刷新 automation.json
（只读计划任务状态，秒级），再 sync_data_to_dist。判据自然成立，不再触发全量 build。
"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PUB = os.path.join(ROOT, "scripts", "bel_goods", "publish_admin.py")


def test_data_only_refreshes_automation_json():
    src = open(PUB, encoding="utf-8").read()
    # 定位 data-only 分支（从 "if a.data_only:" 到 "elif a.skip_data"）
    i = src.find("if a.data_only:")
    j = src.find("elif a.skip_data:", i)
    assert i > 0 and j > i, "找不到 data-only 分支"
    body = src[i:j]
    assert "AUTO_SCRIPT" in body, (
        "--data-only 必须刷新 automation.json（AUTO_SCRIPT），否则新鲜度判据永远不成立")
    assert "sync_data_to_dist" in body, "data-only 仍要把数据拷到 dist"


def test_freshness_files_include_automation():
    """判据仍把 automation.json 算作核心数据（与 data-only 刷新配合）。"""
    src = open(os.path.join(ROOT, "scripts", "panel_refresh.py"), encoding="utf-8").read()
    assert "automation.json" in src and "FRESHNESS_FILES" in src
