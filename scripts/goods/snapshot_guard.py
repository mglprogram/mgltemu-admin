# -*- coding: utf-8 -*-
"""头程跟踪快照完整性守卫（2026-12-22 用户令加）。

背景
----
11-20 / 12-21 两次事故：帕沃尔抓取失败被静默吞掉，快照从 ~300 行掉到 164 行
（只剩 LM739），但任务 rc=0、面板照常发布，看的人以为帕沃尔货全没了。
现在抓取层已经改成「帕沃尔失败就抛错不写盘」，这是第二道防线：
**写盘前对比新旧快照**，行数骤降 / 某账号变 0 行就推飞书群 + 手机告警。

设计红线
--------
1. **永不抛异常、永不阻断主流程** —— 告警通道坏了只能少一条消息，
   不能让抓取任务失败。所有调用都包 try/except。
2. **只在明确异常时告警** —— prune 每天会删已上架满 3 天/已取消，
   行数有正常波动。阈值取「账号从有到无」(铁定异常) 或「行数腰斩」，
   避免天天狼来了。
3. **告警去重** —— 同一天同一类异常只推一次（状态文件按天）。

用法
----
    from snapshot_guard import check_and_alert
    alerts = check_and_alert(old_doc, new_doc, generated_at)
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STATE_FILE = ROOT / "_logs" / "shipment-track" / "guard_alert_state.json"

# 行数骤降阈值：低于这个比例 且 少了至少 MIN_DROP 行才算
DROP_RATIO = 0.6
MIN_DROP = 40
# 账号消失阈值：旧快照某账号 >= 这个数，新快照变 0 才算
ACCOUNT_MIN = 10
KNOWN_ACCOUNTS = ("LM739", "14450")


def account_counts(doc: dict) -> dict[str, int]:
    c = Counter(str(r.get("account") or "") for r in (doc.get("rows") or []))
    return {k: c.get(k, 0) for k in KNOWN_ACCOUNTS}


def check(old: dict | None, new: dict) -> list[str]:
    """返回告警文案列表；没有问题返回空列表。纯函数，不推送、不写文件。"""
    alerts: list[str] = []
    old_rows = len((old or {}).get("rows") or [])
    new_rows = len(new.get("rows") or [])
    if not old_rows:
        return alerts                      # 首次抓取没有基线，不判

    oc, nc = account_counts(old or {}), account_counts(new)
    # ① 账号从有到无 —— 最硬的异常信号（正是这两次事故的形状）
    for acc in KNOWN_ACCOUNTS:
        if oc.get(acc, 0) >= ACCOUNT_MIN and nc.get(acc, 0) == 0:
            alerts.append(
                f"账号 {acc} 从 {oc[acc]} 行变成 0 行 —— 这一批货整批丢失，"
                "大概率是抓取失败被静默吞掉"
            )

    # ② 行数腰斩
    if new_rows < old_rows * DROP_RATIO and (old_rows - new_rows) >= MIN_DROP:
        alerts.append(
            f"总行数从 {old_rows} 骤降到 {new_rows}（-{old_rows - new_rows} 行，"
            f"低于 {int(DROP_RATIO * 100)}%）"
        )
    return alerts


def _already_alerted_today() -> bool:
    try:
        state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        return str(state.get("date") or "") == date.today().isoformat()
    except Exception:  # noqa: BLE001
        return False


def _mark_alerted() -> None:
    try:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        STATE_FILE.write_text(
            json.dumps({"date": date.today().isoformat()}, ensure_ascii=False),
            encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


def check_and_alert(old: dict | None, new: dict, generated_at: str = "",
                    log=print) -> list[str]:
    """检查 + 推送 + 去重。**永不抛异常**。"""
    try:
        alerts = check(old, new)
    except Exception as e:  # noqa: BLE001
        log(f"  ! 快照完整性检查自身出错（忽略）：{type(e).__name__}: {str(e)[:80]}")
        return []
    if not alerts:
        return []
    log(f"  ⚠ 快照完整性告警（{len(alerts)} 条）：" + "；".join(alerts))
    try:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    except Exception:  # noqa: BLE001
        pass
    if _already_alerted_today():
        log("  （今天已推过同类告警，跳过重复推送）")
        return alerts

    title = "TEMU 头程跟踪快照异常"
    body = ("头程跟踪快照完整性检查发现异常，可能有一批货被静默丢弃：\n"
            + "\n".join(f"- {a}" for a in alerts)
            + f"\n生成时间：{generated_at}\n请检查 _logs/shipment-track/daily.log。")
    url = "https://mgltemu.us.ci/#/product/shipment-track"
    try:
        sys.path.insert(0, str(ROOT / "scripts"))
        import notify_push
        res = notify_push.push(title, body, url=url)
        log(f"  告警推送：{res}")
    except Exception as e:  # noqa: BLE001
        log(f"  ! 告警推送失败（忽略）：{type(e).__name__}: {str(e)[:80]}")
    else:
        _mark_alerted()
    return alerts
