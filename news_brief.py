#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
每日科技新闻简报智能体
抓取RSS → 智谱AI生成简报 → 飞书推送
GitHub Actions部署版本（从环境变量读取密钥）
"""

import feedparser
import requests
import json
import os
from datetime import datetime, timedelta
from typing import List, Dict

# ========== 配置区域 ==========
# RSS源列表（按领导偏好配置，已测试可用）
RSS_FEEDS = [
    # 主实例
    "https://rsshub.app/finance/sina/fast",
    "https://rsshub.app/wallstreetcn/live",
    "https://rsshub.app/cls/telegraph",
    # 备用实例
    "https://rsshub.feeded.xyz/finance/sina/fast",
    "https://rsshub.feeded.xyz/wallstreetcn/live",
    "https://rsshub.feeded.xyz/cls/telegraph",
]

# 领导关注的关键词（含权重）
KEYWORDS = {
    # 巨头名称
    "英伟达": 3, "NVIDIA": 3, "OpenAI": 3, "微软": 2, "谷歌": 2, "Meta": 2,
    "亚马逊": 2, "苹果": 2, "SpaceX": 3, "高通": 2, "英特尔": 2, "AMD": 2,
    # 赛道关键词
    "算力": 3, "AI": 2, "大模型": 2, "LLM": 2, "芯片": 2, "半导体": 2,
    "卫星": 2, "星链": 3, "机器人": 2, "人形机器人": 3,
    # 新闻类型
    "投资": 3, "收购": 3, "融资": 3, "财报": 3, "行政令": 3, "政策": 2,
    "突发": 3, "超预期": 3,
}

# 智谱AI API配置（从环境变量读取，安全）
ZHIPU_API_URL = "https://open.bigmodel.cn/api/paas/v4/chat/completions"
# 在GitHub Actions中，密钥通过Secrets传入
ZHIPU_API_KEY = os.environ.get("ZHIPU_API_KEY")

# 飞书机器人配置（从环境变量读取）
FEISHU_WEBHOOK = os.environ.get("FEISHU_WEBHOOK")

# 简报生成参数
MAX_NEWS_COUNT = 8        # 最多保留几条新闻供AI筛选

# ========== 新闻抓取与过滤 ==========
def fetch_news_from_feed(feed_url: str) -> List[Dict]:
    """从RSS源抓取新闻，支持多实例自动轮询"""
    # 定义一组备用的RSSHub实例
    backup_instances = [
        "rsshub.app",
        "rsshub.feeded.xyz",
        "rsshub.rssforever.com",
        "hub.slarker.me"
    ]
    
    # 如果给定的URL是主实例，则生成一个包含所有备用实例的列表
    if "rsshub.app" in feed_url:
        path = feed_url.split("rsshub.app")[-1]
        urls_to_try = [f"https://{instance}{path}" for instance in backup_instances]
    else:
        urls_to_try = [feed_url]
    
    for url in urls_to_try:
        try:
            resp = requests.get(url, timeout=15, headers={"User-Agent": "Mozilla/5.0"})
            if resp.status_code == 200:
                feed = feedparser.parse(resp.content)
                articles = []
                for entry in feed.entries[:30]:
                    pub_time = entry.get("published_parsed") or entry.get("updated_parsed")
                    if not pub_time:
                        continue
                    pub_date = datetime(*pub_time[:6])
                    cutoff = datetime.now() - timedelta(days=1.5)
                    if pub_date < cutoff:
                        continue
                    articles.append({
                        "title": entry.get("title", ""),
                        "summary": entry.get("summary", ""),
                        "link": entry.get("link", ""),
                        "source": url.split("/")[2],
                        "time": pub_date,
                        "score": 0
                    })
                if articles:
                    print(f"  成功从 {url} 获取 {len(articles)} 条")
                    return articles
        except Exception as e:
            print(f"  从 {url} 抓取失败: {e}")
            continue
    
    print(f"  所有实例均无法获取 {feed_url}")
    return []

def calculate_score(article: Dict) -> int:
    """根据关键词计算新闻热度分数"""
    text = f"{article['title']} {article['summary']}".lower()
    score = 0
    for kw, weight in KEYWORDS.items():
        if kw.lower() in text:
            score += weight
    # 标题含重大标记额外加分
    important_markers = ["突发", "重磅", "历史性", "正式", "宣布", "达成", "签署", "收购", "投资"]
    for marker in important_markers:
        if marker in article["title"]:
            score += 1
    return score

def filter_news(all_articles: List[Dict]) -> List[Dict]:
    """综合过滤：去重 + 按分数排序"""
    seen_titles = set()
    filtered = []
    for article in all_articles:
        # 去除重复标题
        if article["title"] in seen_titles:
            continue
        seen_titles.add(article["title"])
        article["score"] = calculate_score(article)
        # 分数低于2分的不保留
        if article["score"] >= 1:
            filtered.append(article)
    # 按分数降序 + 时间降序排序
    filtered.sort(key=lambda x: (-x["score"], x["time"]), reverse=False)
    return filtered[:MAX_NEWS_COUNT]

# ========== 调用智谱AI生成简报 ==========
def generate_briefing(news_list: List[Dict]) -> str:
    """调用智谱AI的免费模型生成简报"""
    if not ZHIPU_API_KEY:
        return "❌ 错误：未找到智谱AI的API密钥 (ZHIPU_API_KEY)，请检查GitHub Secrets配置。"

    # 构建新闻文本
    news_text = ""
    for i, news in enumerate(news_list, 1):
        news_text += f"{i}. 【{news['source']}】{news['title']}\n"
        if news["summary"]:
            news_text += f"   摘要：{news['summary'][:200]}...\n"
        news_text += f"   链接：{news['link']}\n\n"

    # 构建prompt
    prompt = f"""你是科技产业信息简报助手。根据以下今日候选新闻列表（已按重要性初步排序），生成一份符合领导阅读习惯的简报。

## 领导习惯
1. 只保留真正重磅的事件：突发投资/并购 > 财报超预期 > 重磅政策 > 头部公司重大产品发布
2. 普通产品迭代、国内小公司融资、纯粹技术论文一律删除
3. 每条简报格式：【标题】一句话事件描述。为什么重要：[1-2句影响分析]
4. 标题要包含数字或对比词，如"超预期""历史性""上调""下跌"
5. 如果候选新闻中没有足够重磅的内容，请直接输出："今日无符合标准的重磅事件"

## 候选新闻列表
{news_text}

请输出最终简报："""

    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {ZHIPU_API_KEY}"
    }
    payload = {
        "model": "glm-4-flash",  # 指定免费模型
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.5,
        "max_tokens": 2000
    }

    try:
        resp = requests.post(ZHIPU_API_URL, headers=headers, json=payload, timeout=30)
        if resp.status_code == 200:
            result = resp.json()
            return result["choices"][0]["message"]["content"]
        else:
            return f"智谱AI API调用失败：{resp.status_code}\n{resp.text}"
    except Exception as e:
        return f"调用智谱AI失败：{e}"

# ========== 推送消息 ==========
def send_to_feishu(content: str) -> bool:
    """推送到飞书群"""
    if not FEISHU_WEBHOOK:
        print("❌ 未设置飞书Webhook，无法推送")
        return False

    payload = {
        "msg_type": "text",
        "content": {"text": content}
    }
    try:
        resp = requests.post(FEISHU_WEBHOOK, json=payload, timeout=10)
        if resp.status_code == 200:
            return True
        else:
            print(f"飞书推送失败：{resp.status_code} - {resp.text}")
            return False
    except Exception as e:
        print(f"飞书推送失败：{e}")
        return False

# ========== 主流程 ==========
def main():
    print(f"[{datetime.now()}] 开始生成简报...")

    # 检查必要的环境变量是否已配置
    if not ZHIPU_API_KEY:
        print("❌ 错误：未设置ZHIPU_API_KEY环境变量")
        return
    if not FEISHU_WEBHOOK:
        print("⚠️ 警告：未设置FEISHU_WEBHOOK，将只打印简报内容不推送")

    # 1. 抓取所有源
    all_news = []
    for feed_url in RSS_FEEDS:
        print(f"  抓取: {feed_url}")
        articles = fetch_news_from_feed(feed_url)
        all_news.extend(articles)
        print(f"      获取 {len(articles)} 条")

    # 2. 过滤排序
    filtered_news = filter_news(all_news)
    print(f"  过滤后保留 {len(filtered_news)} 条")

    if not filtered_news:
        output = "【今日新闻简报】\n\n今日无符合标准的重磅事件。"
    else:
        # 3. 调用AI生成简报
        output = generate_briefing(filtered_news)

    # 4. 添加头部信息
    today_str = datetime.now().strftime("%Y年%m月%d日")
    output = f"简报\n📰 科技新闻简报 · {today_str}\n━━━━━━━━━━━━━━━━━━━━\n\n{output}\n━━━━━━━━━━━━━━━━━━━━\n生成时间：{datetime.now().strftime('%H:%M:%S')}\n🤖 智能体自动生成"

    # 5. 推送到飞书
    if FEISHU_WEBHOOK:
        if send_to_feishu(output):
            print("✅ 已推送到飞书")
        else:
            print("❌ 飞书推送失败")

    print(f"[{datetime.now()}] 简报生成完成")

if __name__ == "__main__":
    main()
