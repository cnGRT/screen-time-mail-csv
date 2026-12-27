# -*- coding: utf-8 -*-
"""
把 iOS 快捷指令导出的屏幕时长 txt 整理成 Excel 友好的 CSV。

用法：
    python tidy_records.py

约定：
- txt 放进「收件箱」文件夹；文件名里带日期（如 2026-12-20.txt）最好，
  没有就用文件的修改日期当天。
- 每行格式：应用名 (X小时Y分钟) / 应用名 (X分钟) / 应用名 (X小时)
- 处理完的 txt 移到「已归档」，不会重复统计。
- 输出两个文件：
    屏幕时长明细.csv  —— 长表：日期,应用,分钟,原始文本
    屏幕时长汇总.csv  —— 宽表：日期,应用1,应用2,...,当日合计（Excel 直接打开）
"""
import re
import csv
import html
import shutil
import sys
from pathlib import Path
from datetime import datetime

BASE = Path(__file__).resolve().parent
INBOX = BASE / "收件箱"
ARCHIVE = BASE / "已归档"
DETAIL = BASE / "屏幕时长明细.csv"
SUMMARY = BASE / "屏幕时长汇总.csv"

LINE_RE = re.compile(r"^\s*(.+?)\s*[（(]\s*([^）)]*)\s*[）)]\s*$")
HOUR_RE = re.compile(r"(\d+)\s*(?:小时|h|H)")
MIN_RE = re.compile(r"(\d+)\s*(?:分钟|分|min|m\b)")
SEC_RE = re.compile(r"(\d+)\s*(?:秒|s\b|sec|seconds?)")


def to_minutes(text: str) -> int:
    h = HOUR_RE.search(text)
    m = MIN_RE.search(text)
    s = SEC_RE.search(text)
    total = 0
    if h:
        total += int(h.group(1)) * 60
    if m:
        total += int(m.group(1))
    if not h and not m and not s:
        # 只有数字且没匹配到单位时，按分钟处理
        n = re.search(r"\d+", text)
        if n:
            total = int(n.group(0))
    else:
        # 秒四舍五入计入分钟（原始秒数保留在「原始文本」列）
        total += round(int(s.group(1)) / 60) if s else 0
    return total


def normalize_text(text):
    """兼容 HTML 换行：iOS 快捷指令有时把换行写成 <br/>，整封邮件挤成一行。"""
    if "<" not in text and "&" not in text:
        return text
    text = re.sub(r"(?i)<\s*br\s*/?\s*>", "\n", text)
    text = re.sub(r"(?i)</\s*(?:p|div|li|tr|h[1-6])\s*>", "\n", text)
    text = re.sub(r"<[^>]*>", "", text)
    text = html.unescape(text)
    return re.sub(r"\n{2,}", "\n", text)


def date_from(path: Path) -> str:
    m = re.search(r"(20\d{2})[-_.年]?(\d{1,2})[-_.月]?(\d{1,2})", path.stem)
    if m:
        return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    return datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d")


def parse_txt(path: Path):
    rows = []
    raw = normalize_text(path.read_text(encoding="utf-8-sig", errors="ignore"))
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        m = LINE_RE.match(line)
        if m:
            app, dur_text = m.group(1).strip(), m.group(2).strip()
        else:
            # 容错：整行当应用名，时长 0
            app, dur_text = line, ""
        rows.append((app, to_minutes(dur_text), line))
    return rows


def read_existing_rows():
    if not DETAIL.exists():
        return []
    with DETAIL.open("r", encoding="utf-8-sig", newline="") as f:
        return [
            {
                "日期": r.get("日期", ""),
                "应用": r.get("应用", ""),
                "分钟": int(r.get("分钟", 0) or 0),
                "原始文本": r.get("原始文本", ""),
            }
            for r in csv.DictReader(f)
        ]


def write_outputs(rows):
    # 明细（长表）
    with DETAIL.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["日期", "应用", "分钟", "原始文本"])
        for r in rows:
            w.writerow([r["日期"], r["应用"], r["分钟"], r["原始文本"]])

    # 汇总（宽表）：日期 + 各应用 + 当日合计
    apps = sorted({r["应用"] for r in rows})
    by_date = {}
    for r in rows:
        by_date.setdefault(r["日期"], {})[r["应用"]] = r["分钟"]
    with SUMMARY.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["日期"] + apps + ["当日合计"])
        for d in sorted(by_date):
            vals = [by_date[d].get(a, 0) for a in apps]
            w.writerow([d] + vals + [sum(vals)])


def main():
    INBOX.mkdir(parents=True, exist_ok=True)
    ARCHIVE.mkdir(parents=True, exist_ok=True)

    files = sorted([p for p in INBOX.iterdir() if p.suffix.lower() == ".txt"])
    if not files:
        print("[i] 收件箱里没有 txt 文件，无需整理。")
        return

    rows = read_existing_rows()
    # 已统计过的 (日期, 应用) 直接跳过，避免重复
    seen = {(r["日期"], r["应用"]) for r in rows}

    added = 0
    for p in files:
        day = date_from(p)
        for app, mins, raw in parse_txt(p):
            if (day, app) in seen:
                continue
            rows.append({"日期": day, "应用": app, "分钟": mins, "原始文本": raw})
            seen.add((day, app))
            added += 1
        ARCHIVE.mkdir(exist_ok=True)
        shutil.move(str(p), str(ARCHIVE / p.name))

    write_outputs(rows)

    print(f"[✓] 新处理 {len(files)} 个文件，新增 {added} 条记录，累计 {len(rows)} 条。")
    print(f"    明细：{DETAIL}")
    print(f"    汇总：{SUMMARY}")

    # 控制台打印最近一天的汇总
    if rows:
        latest = max(r["日期"] for r in rows)
        today = [r for r in rows if r["日期"] == latest]
        today.sort(key=lambda r: r["分钟"], reverse=True)
        print(f"\n最近一天（{latest}）：")
        for r in today:
            print(f"    {r['应用']}: {r['分钟']} 分钟")
        print(f"    —— 合计 {sum(r['分钟'] for r in today)} 分钟")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"[!] 出错：{e}", file=sys.stderr)
        raise
