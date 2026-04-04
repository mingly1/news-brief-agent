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

def generate_candidates(news_list: List[Dict]) -> List[Dict]:
    """
    调用AI，为每条新闻生成结构化候选内容
    返回格式: [{"title": "...", "summary": "...", "points": ["观点1", "观点2"]}]
    """
    if not ZHIPU_API_KEY:
        return []
    
    # 构建新闻文本
    news_text = ""
    for i, news in enumerate(news_list, 1):
        news_text += f"{i}. 标题：{news['title']}\n   摘要：{news['summary'][:200]}\n   链接：{news['link']}\n\n"
    
    prompt = f"""你是科技产业分析师。请为以下每条新闻生成一个候选简报条目，格式严格如下：

（一）【分类标签】新闻标题
提要：一句话概括新闻核心事实（30字以内）。
为什么重要：
1. 第一个观点（60字以内，侧重行业影响、竞争格局、技术路线等）
2. 第二个观点（60字以内，侧重资本、政策、商业模式等）

注意：
- 分类标签可以是：【重磅投资】【财报解读】【政策风向】【巨头动态】【技术突破】等，根据内容选择。
- 如果新闻太次要或不值得写，直接输出“（X）跳过”。
- 只输出结果，不要额外解释。

新闻列表：
{news_text}
"""
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {ZHIPU_API_KEY}"
    }
    payload = {
        "model": "glm-4-flash",
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.5,
        "max_tokens": 3000
    }
    try:
        resp = requests.post(ZHIPU_API_URL, headers=headers, json=payload, timeout=45)
        if resp.status_code == 200:
            result = resp.json()
            content = result["choices"][0]["message"]["content"]
            # 解析内容为结构化列表（简单按行分割，实际可以更严谨）
            candidates = parse_candidates(content)
            return candidates
        else:
            print(f"生成候选失败: {resp.status_code}")
            return []
    except Exception as e:
        print(f"调用失败: {e}")
        return []

def parse_candidates(raw_text: str) -> List[Dict]:
    """解析AI返回的候选文本为结构化数据"""
    candidates = []
    # 按行分割，简单提取（可根据需要改进）
    lines = raw_text.strip().split('\n')
    current = {}
    for line in lines:
        if line.startswith('（') and '）' in line and '【' in line:
            if current:
                candidates.append(current)
            # 解析标题行，例如 "（一）【重磅投资】总投资50亿元..."
            idx = line.find('】')
            if idx != -1:
                title = line[idx+1:].strip()
                tag = line[line.find('【')+1:line.find('】')]
            else:
                title = line
                tag = "其他"
            current = {"tag": tag, "title": title, "summary": "", "points": []}
        elif line.startswith('提要：'):
            current["summary"] = line.replace('提要：', '').strip()
        elif line.startswith('1.') or line.startswith('2.'):
            current["points"].append(line.strip())
    if current:
        candidates.append(current)
    return candidates


def load_leader_templates() -> str:
    """读取领导认可的10篇简报模板"""
    template_path = "templates/leader_favorites.txt"
    if os.path.exists(template_path):
        with open(template_path, "r", encoding="utf-8") as f:
            return f.read()
    else:
        return "暂无历史模板，请按通用风格输出。"



# ========== 调用智谱AI生成简报 ==========
def generate_final_briefing(candidates: List[Dict]) -> str:
    """使用历史模板风格，从候选列表中精选并生成最终简报"""
    if not candidates:
        return "今日无符合标准的重磅事件。"
    
    templates = load_leader_templates()
    
    # 构建候选文本
    candidates_text = ""
    for i, c in enumerate(candidates, 1):
        candidates_text += f"候选{i}：\n"
        candidates_text += f"标题：{c.get('title', '')}\n"
        candidates_text += f"提要：{c.get('summary', '')}\n"
        candidates_text += f"观点：{'; '.join(c.get('points', []))}\n\n"
    
    prompt = f"""你是资深科技产业主编。请严格模仿以下“领导认可的简报风格”，从候选新闻中精选出最重磅的3-5条（不超过5条），按照相同的风格和结构重新组织，输出最终简报。

## 领导认可的历史简报风格（请模仿其语气、用词、观点深度）
{templates}

## 今日候选新闻（由AI预生成）
{candidates_text}

## 输出要求
1. 只保留真正重磅的事件（投资、财报、政策、巨头重大产品）。
2. 每条格式：
   （一）【标签】标题
   提要：...
   为什么重要：
   1. ...
   2. ...
3. 标题要包含数字或对比词。
4. 如果候选中没有重磅事件，输出“今日无符合标准的重磅事件”。
5. 最后不需要额外总结。

请直接输出最终简报：
"""
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {ZHIPU_API_KEY}"
    }
    payload = {
        "model": "glm-4-flash",
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.5,
        "max_tokens": 2500
    }
    try:
        resp = requests.post(ZHIPU_API_URL, headers=headers, json=payload, timeout=45)
        if resp.status_code == 200:
            result = resp.json()
            return result["choices"][0]["message"]["content"]
        else:
            return f"生成简报失败：{resp.status_code}"
    except Exception as e:
        return f"调用失败：{e}"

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
    
    # 1. 抓取新闻
    all_news = []
    for feed_url in RSS_FEEDS:
        articles = fetch_news_from_feed(feed_url)
        all_news.extend(articles)
    
    # 2. 过滤排序
    filtered_news = filter_news(all_news)
    print(f"过滤后保留 {len(filtered_news)} 条")
    
    if not filtered_news:
        final_output = "今日无符合标准的重磅事件。"
    else:
        # 3. 生成10条候选
        candidates = generate_candidates(filtered_news)
        print(f"生成了 {len(candidates)} 条候选")
        
        # 4. 模仿模板生成最终简报
        final_output = generate_final_briefing(candidates)
    
    # 5. 添加头部和尾部
    today_str = datetime.now().strftime("%Y年%m月%d日")
    output = f"简报\n📰 科技新闻简报 · {today_str}\n━━━━━━━━━━━━━━━━━━━━\n\n{final_output}\n━━━━━━━━━━━━━━━━━━━━\n生成时间：{datetime.now().strftime('%H:%M:%S')}\n🤖 智能体自动生成"
    
    # 6. 推送飞书
    if FEISHU_WEBHOOK:
        send_to_feishu(output)
    
    print("简报生成完成")

if __name__ == "__main__":
    main()
