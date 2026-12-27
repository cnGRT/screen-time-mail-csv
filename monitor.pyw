# -*- coding: utf-8 -*-
"""
静默常驻监控：每 5 分钟拉一次邮箱，处理屏幕时长邮件（ScreenTime）→ 整理成 CSV。
用 pythonw 运行，无黑窗口。放到启动文件夹即可开机自启（见 autostart.vbs）。
"""
import os
import subprocess
import sys
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent
FETCH = BASE / "fetch_mail.py"
TIDY = BASE / "tidy_records.py"
PYTHONW = Path(sys.executable)
LOG = BASE / "运行日志.txt"
INTERVAL = 300  # 5 分钟
CHILD_ENV = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")


def log(msg):
    try:
        with LOG.open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
    except Exception:
        pass


def run(script, label):
    try:
        result = subprocess.run(
            [str(PYTHONW), str(script)],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            env=CHILD_ENV, timeout=300,
        )
        out = (result.stdout or "").strip().replace("\n", " | ")
        log(f"{label}：{out}")
        if result.returncode != 0:
            log(f"{label}出错：" + (result.stderr or "").strip().replace("\n", " | "))
            return False
        return True
    except Exception as e:
        log(f"{label}异常：{e}")
        return False


def main():
    log("屏幕时长监控启动")
    while True:
        if (BASE / "config.json").exists():
            ok = run(FETCH, "拉邮件")
            run(TIDY, "整理")
            # 拉邮件失败（如临时 DNS 抖动）时 1 分钟后快速重试：
            # 电脑每天只短时间在线也能自愈，不必等满 5 分钟
            time.sleep(60 if not ok else INTERVAL)
        else:
            log("缺少 config.json，跳过本轮")
            time.sleep(INTERVAL)


if __name__ == "__main__":
    main()
