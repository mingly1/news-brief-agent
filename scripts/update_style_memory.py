#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import re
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

    recent_logs = logs[-30:]

    topic_preferences = list(style_memory.get("topic_preferences", []))
    topic_penalties = list(style_memory.get("topic_penalties", []))
    style_preferences = list(style_memory.get("style_preferences", []))
    banned_phrases = list(style_memory.get("banned_phrases", []))
    selection_rules = list(style_memory.get("selection_rules", []))

    for log in recent_logs:
        feedback_text = str(log.get("feedback_text", "")).strip()
        best_item = str(log.get("best_item", "")).strip()
        worst_item = str(log.get("worst_item", "")).strip()
        total_score = int(log.get("total_score", 0) or 0)

        issue_types = str(log.get("issue_types", "")).strip()
        preferred_directions = str(log.get("preferred_directions", "")).strip()
        suppressed_directions = str(log.get("suppressed_directions", "")).strip()
        keep_items = str(log.get("keep_items", "")).strip()
        drop_items = str(log.get("drop_items", "")).strip()

        issues = [x.strip() for x in re.split(r"[；;,，]", issue_types) if x.strip()]
        prefers = [x.strip() for x in re.split(r"[；;,，]", preferred_directions) if x.strip()]
        suppresses = [x.strip() for x in re.split(r"[；;,，]", suppressed_directions) if x.strip()]

        # 1) 先吃结构化“问题类型”
        if "旧闻重复" in issues:
            topic_penalties.append("旧闻重复")
            selection_rules.append("压低已推送过的旧闻")
            selection_rules.append("优先保留当天或近24小时新动作")

        if "跑题" in issues:
            topic_penalties.append("跑题")
            selection_rules.append("只保留科技巨头重大商业动作或美国对华重大政策")

        if "重要性不足" in issues:
            topic_penalties.append("重要性不足")
            selection_rules.append("压低弱相关或边缘话题")

        if "点评空泛" in issues:
            style_preferences.append("点评必须解释商业动作背后的资源配置或竞争格局变化")
            banned_phrases.append("有助于提升竞争力")
            banned_phrases.append("具有积极影响")

        if "风格不对" in issues:
            style_preferences.append("使用更短、更判断式的表达")
            style_preferences.append("先给判断，再给原因")

        if "标题不干净" in issues:
            selection_rules.append("标题只保留核心动作，不带股价尾巴或市场反应")

        if "宏观评论" in issues:
            topic_penalties.append("宏观市场评论")
            selection_rules.append("不保留宏观市场评论")

        if "榜单/排名" in issues:
            topic_penalties.append("榜单类新闻")
            selection_rules.append("不保留榜单或排名类新闻")

        if "社会新闻" in issues:
            topic_penalties.append("社会治安新闻")
            selection_rules.append("不保留社会治安新闻")

        if "不是科技巨头商业动作" in issues:
            topic_penalties.append("非科技巨头商业动作")
            selection_rules.append("只保留科技巨头主体动作")

        if "不是美国对华政策" in issues:
            topic_penalties.append("非美国对华政策")
            selection_rules.append("非美国对华政策稿件要压低")

        # 2) 再吃结构化“推荐方向/需压低方向”
        for item in prefers:
            topic_preferences.append(item)

        for item in suppresses:
            topic_penalties.append(item)

        # 3) 从 best/worst item 反推偏好
        if best_item:
            if "技术委员会" in best_item or "cto" in best_item.lower():
                topic_preferences.append("科技巨头组织调整")
            if "数据中心" in best_item or "电力" in best_item or "燃料电池" in best_item:
                topic_preferences.append("AI基础设施")
                topic_preferences.append("资本开支")
            if "限制" in best_item or "法案" in best_item or "禁令" in best_item:
                topic_preferences.append("政策限制与规则变化")

        if worst_item:
            if "股价" in worst_item:
                topic_penalties.append("股价尾巴")
                selection_rules.append("标题不保留股价反应")
            if "阿里" in worst_item and ("技术委员会" in worst_item or "CTO" in worst_item):
                selection_rules.append("组织调整类旧闻去重更严格")

        # 4) 最后才用自由文本补充
        if "不要带股价尾巴" in feedback_text or "股价尾巴" in feedback_text:
            topic_penalties.append("股价尾巴")
            selection_rules.append("标题只保留核心动作，不带股价尾巴")

        if "经营动作分析" in feedback_text or "更像经营动作" in feedback_text:
            style_preferences.append("点评优先解释经营动作本身")
            style_preferences.append("优先解释资源配置、成本结构、进入门槛")

        if "已经过时" in feedback_text or "已经看过" in feedback_text or "不是当天新闻" in feedback_text:
            topic_penalties.append("旧闻重复")
            selection_rules.append("压低非当天且已讨论过的新闻")
            selection_rules.append("提高去重窗口到10-14天")

        if total_score <= 2:
            banned_phrases.append("体现了市场信心")
            banned_phrases.append("具有积极影响")

        if total_score >= 4:
            style_preferences.append("保持简洁判断式表述")
            selection_rules.append("优先保留高重要性、强时效的重大动作")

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
