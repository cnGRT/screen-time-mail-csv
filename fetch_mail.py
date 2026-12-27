# -*- coding: utf-8 -*-
"""
从 QQ 邮箱收取 iOS 快捷指令发来的屏幕时长邮件，存成 txt 到收件箱。

前提：
1. QQ 邮箱开启 IMAP/SMTP 服务，拿到 16 位授权码（不是登录密码）
2. 把 config.example.json 复制为 config.json，填入邮箱和授权码
3. iOS 快捷指令把时长内容作为邮件正文发给自己，主题以英文 ScreenTime 开头（QQ 邮箱 IMAP 不支持中文主题搜索）
"""
import imaplib
import email
import html
import json
import re
import sys
from pathlib import Path
from datetime import datetime, timedelta
from email.header import decode_header

BASE = Path(__file__).resolve().parent
CONFIG = BASE / "config.json"
INBOX = BASE / "收件箱"
WEEKLY = BASE / "周报"  # 周报单独存放，不进日粒度 CSV


def decode_subject(raw):
    if not raw:
        return ""
    parts = decode_header(raw)
    out = []
    import codecs
    for chunk, enc in parts:
        if isinstance(chunk, bytes):
            try:
                codecs.lookup(enc or "utf-8")
                out.append(chunk.decode(enc or "utf-8", errors="ignore"))
            except LookupError:
                out.append(chunk.decode("utf-8", errors="ignore"))
        else:
            out.append(chunk)
    return "".join(out)


def email_date(msg):
    """从邮件主题或日期提取 YYYY-MM-DD"""
    subject = decode_subject(msg.get("Subject", ""))
    m = re.search(r"(20\d{2})\s*[-_/.年]?\s*(\d{1,2})\s*[-_/.月]?\s*(\d{1,2})", subject)
    if m:
        return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    d = msg.get("Date", "")
    parsed = email.utils.parsedate_to_datetime(d) if d else None
    if parsed:
        return parsed.strftime("%Y-%m-%d")
    return datetime.now().strftime("%Y-%m-%d")


def _decode(part):
    import codecs
    charset = part.get_content_charset() or "utf-8"
    payload = part.get_payload(decode=True)
    if payload is None:
        return ""
    try:
        codecs.lookup(charset)
        return payload.decode(charset, errors="ignore")
    except LookupError:
        return payload.decode("utf-8", errors="ignore")


def body_text(msg):
    """取时长文本：优先邮件正文；正文为空时兜底取 .txt 附件内容。
    iOS 快捷指令把「已保存的文件」放进邮件内容时，邮件会变成附件而非正文。"""
    # 1. 普通正文（非附件 text/plain）
    if msg.is_multipart():
        for part in msg.walk():
            cd = (part.get("Content-Disposition") or "").lower()
            if part.get_content_type() == "text/plain" and "attachment" not in cd:
                t = _decode(part)
                if t.strip():
                    return t
    else:
        t = _decode(msg)
        if t.strip():
            return t
    # 2. 附件兜底（.txt 或 text/plain 附件）
    for part in msg.walk():
        cd = (part.get("Content-Disposition") or "").lower()
        fn = part.get_filename() or ""
        if "attachment" in cd or fn.lower().endswith(".txt"):
            t = _decode(part)
            if t.strip():
                return t
    return ""


def normalize_text(text):
    """iOS 快捷指令可能把 HTML 当纯文本发出：换行变成 <br/>，整封邮件挤成一行。"""
    if "<" not in text and "&" not in text:
        return text
    text = re.sub(r"(?i)<\s*br\s*/?\s*>", "\n", text)
    text = re.sub(r"(?i)</\s*(?:p|div|li|tr|h[1-6])\s*>", "\n", text)
    text = re.sub(r"<[^>]*>", "", text)
    text = html.unescape(text)
    return re.sub(r"\n{2,}", "\n", text)


def main():
    if not CONFIG.exists():
        print("[!] 缺少 config.json，请先复制 config.example.json 并填写。")
        sys.exit(1)
    cfg = json.loads(CONFIG.read_text(encoding="utf-8-sig"))
    user = cfg["邮箱地址"]
    pwd = cfg["授权码"]
    host = cfg.get("IMAP服务器", "imap.qq.com")
    kw_cfg = cfg.get("邮件主题关键词", "ScreenTime")
    keywords = kw_cfg if isinstance(kw_cfg, list) else [kw_cfg]
    # 归一化后比较：忽略大小写与空格，兼容 "ScreenTime" / "screen time"
    def norm(s):
        return re.sub(r"\s+", "", s).lower()
    norm_kws = [norm(k) for k in keywords if norm(k)]
    # 周报分流词：命中就写到「周报」目录，不进日常统计（本地判断，中文也能用）
    weekly_cfg = cfg.get("周报主题关键词", ["Weekly", "周报"])
    weekly_kws = weekly_cfg if isinstance(weekly_cfg, list) else [weekly_cfg]
    norm_weekly = [norm(k) for k in weekly_kws if norm(k)]

    INBOX.mkdir(parents=True, exist_ok=True)
    WEEKLY.mkdir(parents=True, exist_ok=True)
    # 网络偶发抖动（getaddrinfo failed）时，单次运行内部重试 3 次自愈，
    # 避免电脑只短时间在线时因一次抖动整轮空跑
    mail = None
    last_err = None
    for attempt in range(3):
        try:
            mail = imaplib.IMAP4_SSL(host)
            mail.login(user, pwd)
            break
        except Exception as e:
            last_err = e
            mail = None
            if attempt < 2:
                import time
                time.sleep(3)
    if mail is None:
        raise last_err

    # 用服务器端 SUBJECT 搜索：中文主题 QQ 邮箱 IMAP 不支持，必须用英文关键词。
    # iOS 快捷指令的主题请设为：ScreenTime 2026-12-20
    # 扫 INBOX（iOS 发来的）和 Sent（自发自收的测试邮件），靠行去重不会重复统计。
    saved = 0
    weekly_saved = 0
    for folder in ("INBOX", "Sent"):
        try:
            typ, _ = mail.select(folder)
            if typ != "OK":
                continue
        except Exception:
            continue
        # 每个关键词分别做服务器搜索再取并集，避免 IMAP OR 语法兼容问题
        ids = set()
        for kw in keywords:
            typ, data = mail.search(None, f'(UNSEEN SUBJECT "{kw}")')
            if data and data[0]:
                ids.update(data[0].split())
        ids = sorted(ids, key=lambda x: int(x))
        for mid in ids:
            typ, d = mail.fetch(mid, "(RFC822)")
            if not d or not d[0] or not isinstance(d[0][1], bytes):
                continue
            msg = email.message_from_bytes(d[0][1])
            subject = decode_subject(msg.get("Subject", ""))
            if not any(k in norm(subject) for k in norm_kws):
                continue
            text = normalize_text(body_text(msg)).strip()
            if not text:
                continue
            day = email_date(msg)
            # 周报与日报分流：周报写「周报/」，整理脚本只扫「收件箱/」，互不干扰
            is_weekly = any(k in norm(subject) for k in norm_weekly)
            target = WEEKLY if is_weekly else INBOX
            out = target / f"{day}.txt"
            # 同一天多次采样：按行去重追加
            existing = out.read_text(encoding="utf-8").splitlines() if out.exists() else []
            added = 0
            for line in text.splitlines():
                line = line.strip()
                if line and line not in existing:
                    existing.append(line)
                    added += 1
            if added:
                out.write_text("\n".join(existing) + "\n", encoding="utf-8")
                saved += 1
                if is_weekly:
                    weekly_saved += 1
            # 处理完标记已读（不删除，留底）
            mail.store(mid, "+FLAGS", "(\\Seen)")

    mail.logout()
    print(f"[✓] 本次拉取 {saved} 封时长邮件（含周报 {weekly_saved} 封），"
          f"收件箱现有 {len(list(INBOX.glob('*.txt')))} 个 txt，"
          f"周报目录 {len(list(WEEKLY.glob('*.txt')))} 个 txt。")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"[!] 拉取失败：{e}", file=sys.stderr)
        raise
