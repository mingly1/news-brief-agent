#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os
import json
import requests
from pathlib import Path
from datetime import datetime

BASE_DIR = Path(__file__).resolve().parent.parent
MEMORY_DIR = BASE_DIR / "memory"
FEEDBACK_LOG_FILE = MEMORY_DIR / "leader_feedback_log.jsonl"

FEISHU_APP_ID = os.getenv("FEISHU_APP_ID", "")
FEISHU_APP_SECRET = os.getenv("FEISHU_APP_SECRET", "")
FEISHU_BITABLE_APP_TOKEN = os.getenv("FEISHU_BITABLE_APP_TOKEN", "")
FEISHU_BITABLE_TABLE_ID = os.getenv("FEISHU_BITABLE_TABLE_ID", "")

PROCESSED_FIELD_NAME = "是否已处理"


def get_tenant_access_token() -> str:
    url = "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal"
    payload = {
        "app_id": FEISHU_APP_ID,
        "app_secret": FEISHU_APP_SECRET
    }
    resp = requests.post(url, headers=headers, json=payload, timeout=30)
    resp.raise_for_status()
    data = resp.json()
    if data.get("code") != 0:
        raise RuntimeError(f"获取 tenant_access_token 失败: {data}")
    return data["tenant_access_token"]


def search_records(access_token: str) -> list[dict]:
    url = f"https://open.feishu.cn/open-apis/bitable/v1/apps/{FEISHU_BITABLE_APP_TOKEN}/tables/{FEISHU_BITABLE_TABLE_ID}/records/search"
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json"
    }

    all_records = []
    page_token = None

    while True:
        payload = {
            "page_size": 100
        }
        if page_token:
            payload["page_token"] = page_token

        resp = requests.post(url, headers=headers, json=payload, timeout=30)

        print("search_records status:", resp.status_code)
        print("search_records body:", resp.text)

        if resp.status_code != 200:
            raise RuntimeError(f"search_records http error: {resp.status_code} | body={resp.text}")

        data = resp.json()
        if data.get("code") != 0:
            raise RuntimeError(f"查询多维表格记录失败: {data}")

        raw_items = data.get("data", {}).get("items", [])
        items = []

        for item in raw_items:
            fields = item.get("fields", {})
            processed_value = fields.get(PROCESSED_FIELD_NAME)

            if processed_value in (None, "", False, [], {}):
                items.append(item)

        all_records.extend(items)

        page_token = data.get("data", {}).get("page_token")
        has_more = data.get("data", {}).get("has_more", False)
        if not has_more:
            break

    return all_records


def append_feedback_log(record: dict):
    MEMORY_DIR.mkdir(parents=True, exist_ok=True)
    with open(FEEDBACK_LOG_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def map_bitable_record_to_feedback(item: dict) -> dict:
    fields = item.get("fields", {})

    def val(name, default=""):
        v = fields.get(name, default)
        if isinstance(v, list):
            # 单选/多选/人员字段都可能是 list
            return "；".join([str(x.get("text", x)) if isinstance(x, dict) else str(x) for x in v])
        return v

    date_val = val("日期", "")
    if isinstance(date_val, (int, float)):
        # 如果飞书日期返回时间戳毫秒
        try:
            date_val = datetime.fromtimestamp(date_val / 1000).strftime("%Y-%m-%d")
        except Exception:
            date_val = ""

    feedback = {
        "date": date_val or datetime.now().strftime("%Y-%m-%d"),
        "brief_id": str(val("brief_id", "")).strip(),
        "user": str(val("反馈人", "")).strip(),
        "total_score": int(str(val("总分", "0")).strip() or 0),
        "topic_score": int(str(val("选题分", "0")).strip() or 0),
        "importance_score": int(str(val("重要性分", "0")).strip() or 0),
        "style_score": int(str(val("风格分", "0")).strip() or 0),
        "best_item": str(val("最满意的一条", "")).strip(),
        "worst_item": str(val("最不满意的一条", "")).strip(),
        "issue_types": str(val("问题类型", "")).strip(),
        "feedback_text": str(val("意见", "")).strip(),
        "keep_items": str(val("应保留条目", "")).strip(),
        "drop_items": str(val("应删除条目", "")).strip(),
        "preferred_directions": str(val("推荐方向", "")).strip(),
        "suppressed_directions": str(val("需压低方向", "")).strip()
    }
    return feedback


def mark_record_processed(access_token: str, record_id: str):
    url = f"https://open.feishu.cn/open-apis/bitable/v1/apps/{FEISHU_BITABLE_APP_TOKEN}/tables/{FEISHU_BITABLE_TABLE_ID}/records/{record_id}"
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json"
    }
    payload = {
        "fields": {
            PROCESSED_FIELD_NAME: True
        }
    }
    resp = requests.put(url, headers=headers, json=payload, timeout=20)
    resp.raise_for_status()
    data = resp.json()
    if data.get("code") != 0:
        raise RuntimeError(f"标记已处理失败: {data}")


def main():
    token = get_tenant_access_token()
    records = search_records(token)

    if not records:
        print("没有新的未处理反馈")
        return

    for item in records:
        record_id = item.get("record_id", "")
        feedback = map_bitable_record_to_feedback(item)
        append_feedback_log(feedback)
        mark_record_processed(token, record_id)

    print(f"已同步 {len(records)} 条反馈到 {FEEDBACK_LOG_FILE}")


if __name__ == "__main__":
    main()
