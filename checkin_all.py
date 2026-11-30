#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""雨云双账号签到汇总入口。

顺序跑两个账号（各自独立子进程，互不影响），从子进程日志中提取关键行，
最后按统一格式发一条汇总通知，例如：

    雨云签到 2/2成功

    【账号1】
    2026-11-20 02:39:06,280 - INFO - ━━━━━━ 雨云签到 v2.5 账号1 ━━━━━━
    2026-11-20 02:39:29,818 - INFO - 登录成功！
    2026-11-20 02:39:59,687 - INFO - 验证码通过（重试 3 次后成功）
    2026-11-20 02:40:02,707 - INFO - 当前剩余积分: 115700 | +500 | 约为 57.85 元
    2026-11-20 02:40:02,707 - INFO - 任务执行成功！

    【账号2】
    ...
"""
import os
import subprocess
import sys

from notify import send

def load_accounts() -> list[tuple[str, str, str]]:
    """加载账号列表，返回 [(显示名, 用户名, 密码), ...]。

    优先从 RAINYUN_ACCOUNTS 读取（格式：账号1|密码1&账号2|密码2），
    这才是真正的两个不同账号（11-20 起一直用它）。
    只有该变量缺失时才回退到分开的 RAINYUN_USER / RAINYUN_USER_1 Secret。
    """
    accounts_str = os.environ.get("RAINYUN_ACCOUNTS", "").strip()
    if accounts_str:
        accounts = []
        for pair in accounts_str.split("&"):
            parts = pair.split("|", 1)
            if len(parts) == 2 and parts[0].strip() and parts[1].strip():
                accounts.append(
                    (f"账号{len(accounts) + 1}", parts[0].strip(), parts[1].strip())
                )
        if accounts:
            print(f"从 RAINYUN_ACCOUNTS 加载了 {len(accounts)} 个账号", flush=True)
            return accounts

    # 回退：分开的 Secret（注意 _1 可能与 RAINYUN_USER 是同一账号）
    return [
        ("账号1", os.environ.get("RAINYUN_USER", ""), os.environ.get("RAINYUN_PWD", "")),
        ("账号2", os.environ.get("RAINYUN_USER_1", ""), os.environ.get("RAINYUN_PWD_1", "")),
    ]

# 需要从日志里提取的关键行（按出现顺序保留）
KEY_MARKERS = (
    "雨云签到 v",       # 标题横幅
    "登录成功",
    "验证码通过",
    "当前剩余积分:",
    "今日已签到",       # 跳过路径
    "任务执行成功",
    "脚本执行异常终止",
    "请设置 RAINYUN_USER",
)
# 这些词出现时排除该行（登录阶段的"未触发验证码"不是签到验证码，会误导）
EXCLUDE_MARKERS = ("未触发验证码",)


def run_account(label: str, user: str, pwd: str) -> tuple[bool, list[str]]:
    """跑单个账号，返回 (是否成功, 关键日志行列表)。"""
    env = os.environ.copy()
    env["RAINYUN_USER"] = user
    env["RAINYUN_PWD"] = pwd
    env["ACCOUNT_LABEL"] = label
    env["NO_SEND"] = "1"  # 不让子进程自己发通知
    env["PYTHONUNBUFFERED"] = "1"

    print(f"===== 开始签到：{label} =====", flush=True)
    try:
        proc = subprocess.run(
            [sys.executable, "-u", "rainyun.py"],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=600,
        )
        output = proc.stdout or ""
        returncode = proc.returncode
    except subprocess.TimeoutExpired as e:
        output = (e.stdout or "") if isinstance(e.stdout, str) else ""
        returncode = -1

    # 打印完整日志到 Actions 控制台，便于排查
    print(output, flush=True)

    key_lines = []
    for line in output.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        # 只保留带日志格式的行，避免混入 print 提示
        if " - INFO - " not in stripped and " - ERROR - " not in stripped \
                and " - WARNING - " not in stripped:
            continue
        if any(marker in stripped for marker in EXCLUDE_MARKERS):
            continue
        if any(marker in stripped for marker in KEY_MARKERS):
            key_lines.append(stripped)

    success = returncode == 0
    print(f"===== {label} 结果：{'成功' if success else '失败'} (exit={returncode}) =====",
          flush=True)
    return success, key_lines


def main() -> None:
    results = []
    for label, user, pwd in load_accounts():
        if not user or not pwd:
            # 凭据缺失也算一个账号，记录失败行
            line = f"{label}：缺少账号凭据（检查 RAINYUN_ACCOUNTS 格式）"
            print(line, flush=True)
            results.append((label, False, [line]))
            continue
        ok, lines = run_account(label, user, pwd)
        results.append((label, ok, lines))

    ok_count = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    title = f"雨云签到 {ok_count}/{total}{'成功' if ok_count == total else '失败'}"

    parts = []
    for label, ok, key_lines in results:
        block = f"【{label}】\n" + ("\n".join(key_lines) if key_lines else "（无关键日志）")
        parts.append(block)

    content = "\n\n".join(parts)
    print(f"\n===== 发送汇总通知：{title} =====\n{content}", flush=True)
    try:
        send(title, content)
    except Exception as e:
        print(f"汇总通知发送失败: {e}", flush=True)

    sys.exit(0 if ok_count == total else 1)


if __name__ == "__main__":
    main()
