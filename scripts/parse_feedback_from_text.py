#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import re
import json
import argparse
from pathlib import Path
from datetime import datetime

BASE_DIR = Path(__file__).resolve().parent.parent
MEMORY_DIR = BASE_DIR / "memory"
FEEDBACK_LOG_FILE = MEMORY_DIR / "leader_feedback_log.jsonl"


def parse_feedback_text(raw_text: str) -> dict:
    text = raw_text.strip()

    def extract(pattern: str) -> str:
        m = re.search(pattern, text, re.MULTILINE)
        return m.group(1).strip() if m else ""

    total_score = extract(r"总分[：:]\s*([1-5])")
    topic_score = extract(r"选题分[：:]\s*([1-5])")
    importance_score = extract(r"重要性分[：:]\s*([1-5])")
    style_score = extract(r"风格分[：:]\s*([1-5])")
    best_item = extract(r"最满意[：:]\s*(.+)")
    worst_item = extract(r"最不满意[：:]\s*(.+)")
    feedback_text = extract(r"意见[：:]\s*(.+)")

    if not feedback_text:
        # 兜底：去掉标签行后，把剩下内容拼成意见
        cleaned_lines = []
        for line in text.splitlines():
            if re.match(r"^\s*(#反馈|总分|选题分|重要性分|风格分|最满意|最不满意|意见)[：:]", line):
                continue
            if line.strip():
                cleaned_lines.append(line.strip())
        if cleaned_lines:
            feedback_text = " ".join(cleaned_lines)

    return {
        "date": datetime.now().strftime("%Y-%m-%d"),
        "brief_id": datetime.now().strftime("%Y-%m-%d_morning"),
        "user": "",
        "total_score": int(total_score) if total_score else 0,
        "topic_score": int(topic_score) if topic_score else 0,
        "importance_score": int(importance_score) if importance_score else 0,
        "style_score": int(style_score) if style_score else 0,
        "best_item": best_item,
        "worst_item": worst_item,
        "feedback_text": feedback_text
    }


def append_feedback_log(record: dict):
    MEMORY_DIR.mkdir(parents=True, exist_ok=True)
    with open(FEEDBACK_LOG_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--text", type=str, help="直接传入反馈文本")
    parser.add_argument("--file", type=str, help="从文本文件读取反馈")
    parser.add_argument("--user", type=str, default="", help="反馈人")
    parser.add_argument("--brief-id", type=str, default="", help="简报ID")
    parser.add_argument("--print-only", action="store_true", help="只打印解析结果，不写入日志")
    args = parser.parse_args()

    raw_text = ""
    if args.text:
        raw_text = args.text
    elif args.file:
        raw_text = Path(args.file).read_text(encoding="utf-8")
    else:
        raise SystemExit("请用 --text 或 --file 提供反馈内容")

    record = parse_feedback_text(raw_text)

    if args.user:
        record["user"] = args.user
    if args.brief_id:
        record["brief_id"] = args.brief_id

    print(json.dumps(record, ensure_ascii=False, indent=2))

    if not args.print_only:
        append_feedback_log(record)
        print(f"已写入: {FEEDBACK_LOG_FILE}")


if __name__ == "__main__":
    main()
