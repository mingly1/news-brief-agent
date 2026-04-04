#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
每日科技新闻简报智能体
抓取RSS → 智谱AI生成候选 → 模仿领导风格输出最终简报 → 飞书推送
"""

import feedparser
import requests
import json
import os
from datetime import datetime, timedelta
from typing import List, Dict

# ========== 配置区域 ==========
RSS_FEEDS = [
    "https://rsshub.app/finance/sina/fast",
    "https://rsshub.app/wallstreetcn/live",
    "https://rsshub.app/cls/telegraph",
    "https://rsshub.feeded.xyz/finance/sina/fast",
    "https://rsshub.feeded.xyz/wallstreetcn/live",
    "https://rsshub.feeded.xyz/cls/telegraph",
]

KEYWORDS = {
    "英伟达": 4, "NVIDIA": 4, "OpenAI": 4, "微软": 3, "谷歌": 3, "Meta": 3,
    "亚马逊": 3, "SpaceX": 4, "Anthropic": 3, "华为": 3, "阿里": 3, "腾讯": 2,
    "算力": 4, "AI芯片": 4, "大模型": 3, "LLM": 2, "GPU": 3, "TPU": 3,
    "卫星": 3, "星链": 4, "机器人": 2, "人形机器人": 3, "量子计算": 2,
    "投资": 4, "收购": 4, "融资": 4, "财报": 5, "超预期": 5, "上调": 4,
    "行政令": 5, "政策": 4, "突发": 5, "战略": 3, "生态": 3, "竞争": 3,
    "合作": 2, "发布": 1,
    "战略转型": 4, "年度大会": 4, "白皮书": 4, "路线图": 3,
}

ZHIPU_API_URL = "https://open.bigmodel.cn/api/paas/v4/chat/completions"
ZHIPU_API_KEY = os.environ.get("ZHIPU_API_KEY")
FEISHU_WEBHOOK = os.environ.get("FEISHU_WEBHOOK")
BRIEF_MODE = os.environ.get("BRIEF_MODE", "normal")  # normal / feature
MAX_NEWS_COUNT = 10

# ========== 新闻抓取与过滤 ==========
def fetch_news_from_feed(feed_url: str) -> List[Dict]:
    """从单个RSS源抓取新闻"""
    try:
        resp = requests.get(feed_url, timeout=15, headers={"User-Agent": "Mozilla/5.0"})
        if resp.status_code != 200:
            return []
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
                "source": feed_url.split("/")[2],
                "time": pub_date,
                "score": 0
            })
        if articles:
            print(f"  成功从 {feed_url} 获取 {len(articles)} 条")
        return articles
    except Exception as e:
        print(f"  从 {feed_url} 抓取失败: {e}")
        return []

def calculate_score(article: Dict) -> int:
    text = f"{article['title']} {article['summary']}".lower()
    score = 0
    for kw, weight in KEYWORDS.items():
        if kw.lower() in text:
            score += weight
    important_markers = ["突发", "重磅", "历史性", "正式", "宣布", "达成", "签署", "收购", "投资"]
    for marker in important_markers:
        if marker in article["title"]:
            score += 1
    return score

def filter_news(all_articles: List[Dict]) -> List[Dict]:
    seen = set()
    filtered = []
    for a in all_articles:
        if a["title"] in seen:
            continue
        seen.add(a["title"])
        a["score"] = calculate_score(a)
        if a["score"] >= 2:
            filtered.append(a)
    filtered.sort(key=lambda x: (-x["score"], -x["time"].timestamp()))
    return filtered[:MAX_NEWS_COUNT]

def load_selected_examples() -> str:
    """读取领导认可的简报模板（用于模仿风格）"""
    path = "templates/selected_examples.txt"
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    else:
        # 如果没有模板，返回一个默认示例（阿里涨价那篇）
        return """
题目：阿里等企业上调AI算力存储token价格
内容：3月18日，阿里云官网发布《AI算力、存储等产品调价公告》，明确将于2026年4月18日起对全球范围内的AI算力、高性能文件存储等服务价格进行调整，旨在应对“全球AI需求爆发”与“供应链成本上涨”双重压力。平头哥真武810E等算力卡相关服务价格将上涨5%-34%。调价范围涵盖云服务器、智能计算灵骏、人工智能平台PAI、云数据库、数据传输服务、大模型服务平台百炼等全栈云产品，涉及公共云/金融云/政务云/汽车合规云多种业务类型。同产品不同规格采用差异化涨幅，如核心高算力规格涨幅集中在25%-34%，通用规格普遍涨幅为5%。2026年以来，百度、腾讯、亚马逊、谷歌等国内外主流云商密集上调AI算力/存储/模型/网络等服务的价格。
点评：
1. 云计算行业正向“利润优先、价值优先”的高质量阶段发展。一方面，以OpenClaw为代表的AI智能体带动Token消耗量激增，底层算力需求持续扩大，为行业带来盈利机遇。如OpenClaw单次任务Token消耗量约是普通聊天机器人的成百上千倍；受Kimi K2.5模型和Kimi Claw智能体带动，今年1月底以来，Kimi仅20天收入即超过2025年全年总和。另一方面，HBM、NAND等关键存储和算力硬件供应链成本持续上涨，数据中心建设运营成本大幅攀升，叠加高阶算力基础设施迭代加速，云商边际成本随规模扩张呈逆势上升态势。
2. Token生产效率和精细化运营能力已成AI市场竞争关键。阿里云此次涨价具有结构化特征，如核心高算力规格涨幅集中在25%-34%，通用规格普遍涨幅为5%。其本质与英伟达提出的Token价值分层理念高度契合，即高算力资源对应高价值Token场景（大模型训练、智能体推理等），低算力资源匹配基础通用Token场景（常规文本处理等）。AI相关企业必须摒弃“一刀切”的算力采购与Token服务模式，构建“算力-模型-应用”一体化、精细化运营体系，持续提升算力利用效率和Token产出效益。
"""

# ========== 生成候选新闻（10条） ==========
def generate_candidates(news_list: List[Dict]) -> str:
    """调用AI生成10条候选新闻，每条格式为：（一）【标签】题目：...\n内容：...\n点评：\n1. ...\n2. ..."""
    if not ZHIPU_API_KEY:
        return ""
    news_text = ""
    for i, news in enumerate(news_list, 1):
        news_text += f"{i}. 标题：{news['title']}\n   摘要：{news['summary'][:300]}\n   链接：{news['link']}\n\n"
    
    prompt = f"""你是科技产业分析师。请为以下每条新闻生成一个候选简报条目，格式严格如下：

（一）【分类标签】题目：新闻标题（标题需简洁、包含关键信息）
内容：用2-3句话概括新闻核心事实，包含时间、主体、动作、具体数字（如有）、涉及范围。
点评：
1. 第一个观点：侧重行业趋势、竞争格局、供需变化、技术影响（60-80字）
2. 第二个观点：侧重企业战略、资本动向、政策影响、商业模式（60-80字）

注意：
- 分类标签可选：【重磅投资】【财报解读】【政策风向】【巨头动态】【技术突破】【生态合作】【行业趋势】
- 如果新闻属于“普通产品发布”“国内小公司融资”“单一技术论文”，请直接输出“（X）跳过”
- 每个观点要有因果逻辑或数据支撑，不要空泛。
- 参考以下风格（模仿其“题目-内容-点评”结构及语言）：

题目：阿里等企业上调AI算力存储token价格
内容：3月18日，阿里云官网发布调价公告，将于2026年4月18日起对全球AI算力、存储等服务涨价5%-34%，覆盖全栈云产品。核心高算力规格涨幅25%-34%，通用规格涨5%。今年以来百度、腾讯、亚马逊、谷歌等也已密集上调。
点评：
1. 云计算行业转向“利润优先”阶段。AI智能体带动Token消耗激增（如OpenClaw单次任务消耗是普通聊天的千百倍），叠加硬件成本上涨，云商边际成本上升。
2. Token精细化运营成竞争关键。结构化涨幅体现“高算力高价值”分层理念，企业需构建“算力-模型-应用”一体化体系提升效益。

新闻列表：
{news_text}

请输出所有候选（跳过的不输出），每条之间空一行。只输出结果，不要额外解释。"""
    
    headers = {"Authorization": f"Bearer {ZHIPU_API_KEY}", "Content-Type": "application/json"}
    payload = {"model": "glm-4-flash", "messages": [{"role": "user", "content": prompt}], "temperature": 0.5, "max_tokens": 4000}
    try:
        resp = requests.post(ZHIPU_API_URL, json=payload, headers=headers, timeout=60)
        if resp.status_code == 200:
            return resp.json()["choices"][0]["message"]["content"]
        else:
            print(f"生成候选失败: {resp.status_code}")
            return ""
    except Exception as e:
        print(f"调用失败: {e}")
        return ""

# ========== 模仿风格生成最终简报 ==========
def generate_normal_briefing(candidates_text: str) -> str:
    """普刊模式：从候选文本中精选3-5条，模仿历史风格输出最终简报"""
    if not candidates_text.strip():
        return "今日无符合标准的重磅事件。"
    
    examples = load_selected_examples()
    
    prompt = f"""你是资深科技主编。请严格模仿以下“历史选中简报”的风格（题目-内容-点评结构，观点有因果链和数据），从下面的候选新闻中精选最重磅的3-5条，输出最终简报。

## 历史风格示例（必须模仿）
{examples}

## 今日候选新闻（AI预生成）
{candidates_text}

## 输出要求
1. 只保留与历史风格一致的重磅事件（投资、财报、政策、巨头战略）。
2. 每条格式完全按照示例：
   （一）【标签】题目：...
   内容：...
   点评：
   1. ...
   2. ...
3. 标题要包含核心主体和动作，不加多余修饰。
4. 内容要包含时间、具体数字、涉及范围。
5. 观点要分两点，每点有逻辑链（现象→原因→影响）。
6. 若没有符合的，输出“今日无符合标准的重磅事件”。
7. 只输出最终简报，不要额外解释。
"""
    headers = {"Authorization": f"Bearer {ZHIPU_API_KEY}", "Content-Type": "application/json"}
    payload = {"model": "glm-4-flash", "messages": [{"role": "user", "content": prompt}], "temperature": 0.5, "max_tokens": 3000}
    try:
        resp = requests.post(ZHIPU_API_URL, json=payload, headers=headers, timeout=60)
        if resp.status_code == 200:
            return resp.json()["choices"][0]["message"]["content"]
        else:
            return f"生成简报失败：{resp.status_code}"
    except Exception as e:
        return f"调用失败：{e}"

def generate_feature_briefing(candidates_text: str) -> str:
    """专刊模式：暂未完全实现，回退到普刊"""
    print("⚠️ 专刊模式暂未实现，使用普刊模式")
    return generate_normal_briefing(candidates_text)

# ========== 飞书推送 ==========
def send_to_feishu(content: str) -> bool:
    if not FEISHU_WEBHOOK:
        print("❌ 未设置飞书Webhook")
        return False
    payload = {"msg_type": "text", "content": {"text": content}}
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
    print(f"[{datetime.now()}] 开始生成简报，模式：{BRIEF_MODE}")
    
    # 1. 抓取新闻
    all_news = []
    for url in RSS_FEEDS:
        all_news.extend(fetch_news_from_feed(url))
    
    # 2. 过滤
    filtered = filter_news(all_news)
    print(f"过滤后保留 {len(filtered)} 条")
    
    if not filtered:
        final_brief = "今日无符合标准的重磅事件。"
    else:
        # 3. 生成候选（10条左右）
        candidates = generate_candidates(filtered)
        print("候选生成完成，长度:", len(candidates))
        
        # 4. 根据模式生成最终简报
        if BRIEF_MODE == "feature":
            final_brief = generate_feature_briefing(candidates)
        else:
            final_brief = generate_normal_briefing(candidates)
    
    # 5. 组装最终消息
    today_str = datetime.now().strftime("%Y年%m月%d日")
    output = f"简报\n📰 科技新闻简报 · {today_str}\n━━━━━━━━━━━━━━━━━━━━\n\n{final_brief}\n━━━━━━━━━━━━━━━━━━━━\n生成时间：{datetime.now().strftime('%H:%M:%S')}\n🤖 智能体自动生成"
    
    # 6. 推送飞书
    send_to_feishu(output)
    print("简报生成完成")

if __name__ == "__main__":
    main()
