#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import json
from pathlib import Path
from datetime import datetime

BASE_DIR = Path(__file__).resolve().parent.parent
MEMORY_DIR = BASE_DIR / "memory"
STYLE_MEMORY_FILE = MEMORY_DIR / "style_memory.json"
FEEDBACK_LOG_FILE = MEMORY_DIR / "leader_feedback_log.jsonl"


def load_style_memory() -> dict:
    if STYLE_MEMORY_FILE.exists():
        with open(STYLE_MEMORY_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {
        "topic_preferences": [],
        "topic_penalties": [],
        "style_preferences": [],
        "banned_phrases": [],
        "selection_rules": [],
        "max_items": 4,
        "last_updated": ""
    }


def load_feedback_logs() -> list[dict]:
    if not FEEDBACK_LOG_FILE.exists():
        return []

    logs = []
    with open(FEEDBACK_LOG_FILE, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                logs.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return logs


def dedup_keep_order(items: list[str]) -> list[str]:
    seen = set()
    result = []
    for item in items:
        item = item.strip()
        if not item:
            continue
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result


def update_from_feedback(style_memory: dict, logs: list[dict]) -> dict:
    if not logs:
        return style_memory

    recent_logs = logs[-20:]

    topic_preferences = list(style_memory.get("topic_preferences", []))
    topic_penalties = list(style_memory.get("topic_penalties", []))
    style_preferences = list(style_memory.get("style_preferences", []))
    banned_phrases = list(style_memory.get("banned_phrases", []))
    selection_rules = list(style_memory.get("selection_rules", []))

    for log in recent_logs:
        feedback_text = str(log.get("feedback_text", "")).strip()
        worst_item = str(log.get("worst_item", "")).strip()
        best_item = str(log.get("best_item", "")).strip()
        total_score = int(log.get("total_score", 0) or 0)

        lower_text = feedback_text.lower()

        if "不要带股价尾巴" in feedback_text or "股价尾巴" in feedback_text:
            topic_penalties.append("股价尾巴")
            style_preferences.append("标题尽量只保留核心商业动作")
            selection_rules.append("不保留股价尾巴")

        if "经营动作分析" in feedback_text or "更像经营动作" in feedback_text:
            style_preferences.append("点评优先解释商业动作背后的资源配置逻辑")
            style_preferences.append("优先解释组织调整、资本开支、基础设施动作的商业含义")

        if "压低泛评论" in feedback_text or "不要宏观评论" in feedback_text or "宏观评论" in feedback_text:
            topic_penalties.append("宏观市场评论")
            selection_rules.append("不保留宏观市场评论")

        if "榜单" in feedback_text or "排名" in feedback_text:
            topic_penalties.append("榜单类新闻")
            selection_rules.append("不保留榜单类新闻")

        if "社会新闻" in feedback_text or "治安" in feedback_text:
            topic_penalties.append("社会治安新闻")
            selection_rules.append("不保留社会治安事件")

        if best_item:
            if "技术委员会" in best_item or "cto" in best_item.lower() or "阿里" in best_item:
                topic_preferences.append("科技巨头组织调整")
            if "数据中心" in best_item or "电力" in best_item or "燃料电池" in best_item:
                topic_preferences.append("AI基础设施")
                topic_preferences.append("资本开支")

        if total_score <= 2 and feedback_text:
            banned_phrases.append("有助于提升竞争力")
            banned_phrases.append("具有积极影响")

        if total_score >= 4:
            style_preferences.append("保持简洁判断式表述")
            selection_rules.append("优先保留科技巨头重大商业动作")

    style_memory["topic_preferences"] = dedup_keep_order(topic_preferences)
    style_memory["topic_penalties"] = dedup_keep_order(topic_penalties)
    style_memory["style_preferences"] = dedup_keep_order(style_preferences)
    style_memory["banned_phrases"] = dedup_keep_order(banned_phrases)
    style_memory["selection_rules"] = dedup_keep_order(selection_rules)
    style_memory["last_updated"] = datetime.now().strftime("%Y-%m-%d")

    return style_memory


def main():
    MEMORY_DIR.mkdir(parents=True, exist_ok=True)

    style_memory = load_style_memory()
    logs = load_feedback_logs()
    new_style_memory = update_from_feedback(style_memory, logs)

    with open(STYLE_MEMORY_FILE, "w", encoding="utf-8") as f:
        json.dump(new_style_memory, f, ensure_ascii=False, indent=2)

    print("style_memory.json updated successfully")


if __name__ == "__main__":
    main()
