#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os
import json
import requests
from pathlib import Path
from datetime import datetime
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent
MEMORY_DIR = BASE_DIR / "memory"
FEEDBACK_LOG_FILE = MEMORY_DIR / "leader_feedback_log.jsonl"

FEISHU_APP_ID = os.getenv("FEISHU_APP_ID", "")
FEISHU_APP_SECRET = os.getenv("FEISHU_APP_SECRET", "")
FEISHU_BITABLE_APP_TOKEN = os.getenv("FEISHU_BITABLE_APP_TOKEN", "")
FEISHU_BITABLE_TABLE_ID = os.getenv("FEISHU_BITABLE_TABLE_ID", "")

PROCESSED_FIELD_NAME = "是否已处理"

required_envs = {
    "FEISHU_APP_ID": FEISHU_APP_ID,
    "FEISHU_APP_SECRET": FEISHU_APP_SECRET,
    "FEISHU_BITABLE_APP_TOKEN": FEISHU_BITABLE_APP_TOKEN,
    "FEISHU_BITABLE_TABLE_ID": FEISHU_BITABLE_TABLE_ID,
}
missing = [k for k, v in required_envs.items() if not v]
if missing:
    raise RuntimeError(f"缺少环境变量: {', '.join(missing)}")


def _mask(value: str, keep: int = 4) -> str:
    if not value:
        return ""
    if len(value) <= keep * 2:
        return value[:keep] + "***"
    return value[:keep] + "***" + value[-keep:]


def get_tenant_access_token() -> str:
    url = "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal"
    payload = {
        "app_id": FEISHU_APP_ID,
        "app_secret": FEISHU_APP_SECRET
    }

    resp = requests.post(url, json=payload, timeout=30)
    print("get_tenant_access_token status:", resp.status_code)
    print("get_tenant_access_token body:", resp.text)

    if resp.status_code != 200:
        raise RuntimeError(f"获取 tenant_access_token 失败: http={resp.status_code} body={resp.text}")

    data = resp.json()
    if data.get("code") != 0:
        raise RuntimeError(f"获取 tenant_access_token 失败: {data}")

    return data["tenant_access_token"]


def _build_headers(access_token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json; charset=utf-8",
    }


def _is_processed_value(processed_value: Any) -> bool:
    if processed_value is True:
        return True
    if isinstance(processed_value, (int, float)) and processed_value != 0:
        return True
    if isinstance(processed_value, list) and len(processed_value) > 0:
        return True
    if isinstance(processed_value, str) and processed_value.strip() not in ("", "False", "false", "0", "否", "未处理"):
        return True
    return False


def _filter_unprocessed(raw_items: list[dict]) -> list[dict]:
    items: list[dict] = []
    for item in raw_items:
        fields = item.get("fields", {})
        processed_value = fields.get(PROCESSED_FIELD_NAME, None)
        if not _is_processed_value(processed_value):
            items.append(item)
    return items


def _list_records(access_token: str) -> list[dict]:
    """
    优先使用更稳定的 list records 接口，
    避免 search 接口出现 1254002 这种泛失败码。
    """
    url = f"https://open.feishu.cn/open-apis/bitable/v1/apps/{FEISHU_BITABLE_APP_TOKEN}/tables/{FEISHU_BITABLE_TABLE_ID}/records"
    headers = _build_headers(access_token)

    print("list_records app_token:", _mask(FEISHU_BITABLE_APP_TOKEN))
    print("list_records table_id:", FEISHU_BITABLE_TABLE_ID)
    print("list_records url:", url)

    all_records: list[dict] = []
    page_token = None

    while True:
        params = {"page_size": 100}
        if page_token:
            params["page_token"] = page_token

        resp = requests.get(url, headers=headers, params=params, timeout=30)

        print("list_records status:", resp.status_code)
        print("list_records body:", resp.text)

        if resp.status_code != 200:
            raise RuntimeError(f"list_records http error: {resp.status_code} | body={resp.text}")

        data = resp.json()
        if data.get("code") != 0:
            raise RuntimeError(f"列出多维表格记录失败: {data}")

        raw_items = data.get("data", {}).get("items", [])
        all_records.extend(_filter_unprocessed(raw_items))

        page_token = data.get("data", {}).get("page_token")
        has_more = data.get("data", {}).get("has_more", False)
        if not has_more:
            break

    return all_records


def _search_records_fallback(access_token: str) -> list[dict]:
    """
    保留 search 作为兜底，便于兼容少数旧表。
    """
    url = f"https://open.feishu.cn/open-apis/bitable/v1/apps/{FEISHU_BITABLE_APP_TOKEN}/tables/{FEISHU_BITABLE_TABLE_ID}/records/search"
    headers = _build_headers(access_token)

    all_records: list[dict] = []
    page_token = None

    while True:
        payload = {"page_size": 100}
        if page_token:
            payload["page_token"] = page_token

        print("search_records fallback url:", url)
        print("search_records fallback payload:", json.dumps(payload, ensure_ascii=False))

        resp = requests.post(url, headers=headers, json=payload, timeout=30)

        print("search_records fallback status:", resp.status_code)
        print("search_records fallback body:", resp.text)

        if resp.status_code != 200:
            raise RuntimeError(f"search_records http error: {resp.status_code} | body={resp.text}")

        data = resp.json()
        if data.get("code") != 0:
            raise RuntimeError(f"查询多维表格记录失败: {data}")

        raw_items = data.get("data", {}).get("items", [])
        all_records.extend(_filter_unprocessed(raw_items))

        page_token = data.get("data", {}).get("page_token")
        has_more = data.get("data", {}).get("has_more", False)
        if not has_more:
            break

    return all_records


def search_records(access_token: str) -> list[dict]:
    try:
        return _list_records(access_token)
    except Exception as e:
        print("list_records 失败，尝试 fallback 到 search_records。错误：", repr(e))
        return _search_records_fallback(access_token)


def append_feedback_log(record: dict):
    MEMORY_DIR.mkdir(parents=True, exist_ok=True)
    with open(FEEDBACK_LOG_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def map_bitable_record_to_feedback(item: dict) -> dict:
    fields = item.get("fields", {})

    def val(name, default=""):
        v = fields.get(name, default)
        if isinstance(v, list):
            return "；".join(
                [str(x.get("text", x)) if isinstance(x, dict) else str(x) for x in v]
            )
        return v

    def safe_int(v, default=0):
        try:
            return int(str(v).strip())
        except Exception:
            return default

    date_val = val("日期", "")
    if isinstance(date_val, (int, float)):
        try:
            date_val = datetime.fromtimestamp(date_val / 1000).strftime("%Y-%m-%d")
        except Exception:
            date_val = ""

    return {
        "date": date_val or datetime.now().strftime("%Y-%m-%d"),
        "brief_id": str(val("brief_id", "")).strip(),
        "user": str(val("反馈人", "")).strip(),
        "total_score": safe_int(val("总分", "0")),
        "topic_score": safe_int(val("选题分", "0")),
        "importance_score": safe_int(val("重要性分", "0")),
        "style_score": safe_int(val("风格分", "0")),
        "best_item": str(val("最满意的一条", "")).strip(),
        "worst_item": str(val("最不满意的一条", "")).strip(),
        "issue_types": str(val("问题类型", "")).strip(),
        "feedback_text": str(val("意见", "")).strip(),
        "keep_items": str(val("应保留条目", "")).strip(),
        "drop_items": str(val("应删条目", "")).strip(),
        "preferred_directions": str(val("推荐方向", "")).strip(),
        "suppressed_directions": str(val("压低方向", "")).strip()
    }


def mark_record_processed(access_token: str, record_id: str):
    url = f"https://open.feishu.cn/open-apis/bitable/v1/apps/{FEISHU_BITABLE_APP_TOKEN}/tables/{FEISHU_BITABLE_TABLE_ID}/records/{record_id}"
    headers = _build_headers(access_token)
    payload = {
        "fields": {
            PROCESSED_FIELD_NAME: True
        }
    }

    resp = requests.put(url, headers=headers, json=payload, timeout=20)
    print("mark_record_processed status:", resp.status_code)
    print("mark_record_processed body:", resp.text)

    if resp.status_code != 200:
        raise RuntimeError(f"标记已处理 http失败: {resp.status_code} | body={resp.text}")

    data = resp.json()
    if data.get("code") != 0:
        raise RuntimeError(f"标记已处理失败: {data}")


def main():
    token = get_tenant_access_token()
    records = search_records(token)

    if not records:
        print("没有新的未处理反馈")
        return

    synced_count = 0
    for item in records:
        record_id = item.get("record_id", "")
        feedback = map_bitable_record_to_feedback(item)
        append_feedback_log(feedback)
        mark_record_processed(token, record_id)
        synced_count += 1

    print(f"已同步 {synced_count} 条反馈到 {FEEDBACK_LOG_FILE}")


if __name__ == "__main__":
    main()
