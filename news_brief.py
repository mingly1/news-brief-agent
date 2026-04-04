#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
每日科技新闻简报智能体（多模型对比版）
修复 RSS 源失效和解析问题
"""

import feedparser
import requests
import json
import os
import re
from datetime import datetime, timedelta
from typing import List, Dict
from difflib import SequenceMatcher
from concurrent.futures import ThreadPoolExecutor, as_completed

# ========== 配置区域 ==========
RSS_FEEDS = [
    # 快讯类 - 使用更稳定的实例
    "https://rsshub.rssforever.com/finance/sina/fast",
    "https://rsshub.rssforever.com/wallstreetcn/live",
    "https://rsshub.rssforever.com/cls/telegraph",
    "https://hub.slarker.me/finance/sina/fast",
    "https://hub.slarker.me/wallstreetcn/live",
    "https://hub.slarker.me/cls/telegraph",
    # 备用官方源
    "https://www.qbitai.com/feed",          # 量子位（已验证可用）
    "https://www.jiqizhixin.com/feed",      # 机器之心
    # 政府/政策
    "https://www.miit.gov.cn/rss/rss.xml",
    "https://www.miit.gov.cn/rss/zcwj.xml",
    "http://www.caict.ac.cn/rss/rss.xml",
    "https://www.whitehouse.gov/feed/",
    # 巨头官方（部分可能需要代理，但 GitHub Actions 服务器在美国，可以访问）
    "https://nvidianews.nvidia.com/rss.xml",
    "https://blogs.nvidia.com/feed/",
    "https://openai.com/news/rss.xml",
    "https://ai.googleblog.com/feeds/posts/default",
    "https://deepmind.google/blog/rss.xml",
    "https://blogs.microsoft.com/ai/feed/",
    "https://ai.meta.com/blog/feed/",
    "https://damo.alibaba.com/rss",
    "https://ai.tencent.com/feed.xml",
    "https://www.huawei.com/cn/rss",
    "https://www.spacex.com/rss.xml",
    # 学术
    "https://arxiv.org/rss/cs.AI",
    # 海外媒体
    "https://techcrunch.com/tag/artificial-intelligence/feed/",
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

# API配置
ZHIPU_API_URL = "https://open.bigmodel.cn/api/paas/v4/chat/completions"
ZHIPU_API_KEY = os.environ.get("ZHIPU_API_KEY")
DEEPSEEK_API_KEY = os.environ.get("DEEPSEEK_API_KEY")
QWEN_API_KEY = os.environ.get("QWEN_API_KEY")
FEISHU_WEBHOOK = os.environ.get("FEISHU_WEBHOOK")
BRIEF_MODE = os.environ.get("BRIEF_MODE", "normal")
MAX_NEWS_COUNT = 15   # 增加候选数量，避免过滤后太少

# 模型配置
MODELS = {
    "zhipu": {
        "name": "智谱GLM-4-Flash",
        "api_url": "https://open.bigmodel.cn/api/paas/v4/chat/completions",
        "api_key": ZHIPU_API_KEY,
        "model_name": "glm-4-flash",
        "enabled": bool(ZHIPU_API_KEY)
    },
    "deepseek": {
        "name": "DeepSeek-V3",
        "api_url": "https://api.deepseek.com/v1/chat/completions",
        "api_key": DEEPSEEK_API_KEY,
        "model_name": "deepseek-chat",
        "enabled": bool(DEEPSEEK_API_KEY)
    },
    "qwen": {
        "name": "通义千问",
        "api_url": "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
        "api_key": QWEN_API_KEY,
        "model_name": "qwen-turbo",
        "enabled": bool(QWEN_API_KEY)
    }
}

# ========== 新闻抓取与过滤 ==========
def fetch_news_from_feed(feed_url: str) -> List[Dict]:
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
        print(f"  新闻：「{a['title'][:40]}...」 分数：{a['score']}")  # 调试
        if a["score"] >= 1:   # 降低阈值，确保有新闻进入
            filtered.append(a)
    filtered.sort(key=lambda x: (-x["score"], -x["time"].timestamp()))
    return filtered[:MAX_NEWS_COUNT]

# ========== 生成候选新闻 ==========
def generate_candidates(news_list: List[Dict]) -> str:
    if not ZHIPU_API_KEY:
        return ""
    news_text = ""
    for i, news in enumerate(news_list, 1):
        news_text += f"{i}. 标题：{news['title']}\n   摘要：{news['summary'][:300]}\n   链接：{news['link']}\n\n"
    
    prompt = f"""你是科技产业分析师。请为以下每条新闻生成一个候选简报条目，**必须严格按照下面的格式**，不要添加任何Markdown标记或额外说明。

每条新闻的格式如下（注意：题目、内容、点评之间换行，点评的两个观点用1.和2.）：

（一）【分类标签】题目：新闻标题
内容：用2-3句话概括新闻核心事实，包含时间、主体、动作、具体数字、涉及范围。
点评：
1. 第一个观点：侧重行业趋势、竞争格局、供需变化、技术影响（60-80字）
2. 第二个观点：侧重企业战略、资本动向、政策影响、商业模式（60-80字）

示例：
（一）【行业趋势】题目：阿里等企业上调AI算力存储token价格
内容：3月18日，阿里云官网发布调价公告，将于2026年4月18日起对全球AI算力、存储等服务涨价5%-34%，覆盖全栈云产品。核心高算力规格涨幅25%-34%，通用规格涨5%。今年以来百度、腾讯、亚马逊、谷歌等也已密集上调。
点评：
1. 云计算行业转向“利润优先”阶段。AI智能体带动Token消耗激增，叠加硬件成本上涨，云商边际成本上升。
2. Token精细化运营成竞争关键。结构化涨幅体现“高算力高价值”分层理念，企业需构建一体化体系提升效益。

如果某条新闻属于“普通产品发布”“国内小公司融资”“单一技术论文”，请直接输出“（X）跳过”。

现在开始，为以下新闻生成候选条目：

{news_text}

请直接输出结果，不要有任何额外解释或Markdown格式。每条之间空一行。"""
    
    headers = {"Authorization": f"Bearer {ZHIPU_API_KEY}", "Content-Type": "application/json"}
    payload = {"model": "glm-4-flash", "messages": [{"role": "user", "content": prompt}], "temperature": 0.5, "max_tokens": 4000}
    try:
        resp = requests.post(ZHIPU_API_URL, json=payload, headers=headers, timeout=60)
        if resp.status_code == 200:
            content = resp.json()["choices"][0]["message"]["content"]
            print(f"候选生成原始返回长度: {len(content)}")
            return content
        else:
            print(f"生成候选失败: {resp.status_code}")
            return ""
    except Exception as e:
        print(f"调用候选生成失败: {e}")
        return ""

# ========== 加载领导风格模板 ==========
def load_selected_examples() -> str:
    path = "templates/selected_examples.txt"
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    else:
        # 默认模板（阿里涨价）
        return """
题目：阿里等企业上调AI算力存储token价格
内容：3月18日，阿里云官网发布《AI算力、存储等产品调价公告》，明确将于2026年4月18日起对全球范围内的AI算力、高性能文件存储等服务价格进行调整，旨在应对“全球AI需求爆发”与“供应链成本上涨”双重压力。平头哥真武810E等算力卡相关服务价格将上涨5%-34%。调价范围涵盖云服务器、智能计算灵骏、人工智能平台PAI、云数据库、数据传输服务、大模型服务平台百炼等全栈云产品，涉及公共云/金融云/政务云/汽车合规云多种业务类型。同产品不同规格采用差异化涨幅，如核心高算力规格涨幅集中在25%-34%，通用规格普遍涨幅为5%。2026年以来，百度、腾讯、亚马逊、谷歌等国内外主流云商密集上调AI算力/存储/模型/网络等服务的价格。
点评：
1. 云计算行业正向“利润优先、价值优先”的高质量阶段发展。一方面，以OpenClaw为代表的AI智能体带动Token消耗量激增，底层算力需求持续扩大，为行业带来盈利机遇。如OpenClaw单次任务Token消耗量约是普通聊天机器人的成百上千倍；受Kimi K2.5模型和Kimi Claw智能体带动，今年1月底以来，Kimi仅20天收入即超过2025年全年总和。另一方面，HBM、NAND等关键存储和算力硬件供应链成本持续上涨，数据中心建设运营成本大幅攀升，叠加高阶算力基础设施迭代加速，云商边际成本随规模扩张呈逆势上升态势。
2. Token生产效率和精细化运营能力已成AI市场竞争关键。阿里云此次涨价具有结构化特征，如核心高算力规格涨幅集中在25%-34%，通用规格普遍涨幅为5%。其本质与英伟达提出的Token价值分层理念高度契合，即高算力资源对应高价值Token场景（大模型训练、智能体推理等），低算力资源匹配基础通用Token场景（常规文本处理等）。AI相关企业必须摒弃“一刀切”的算力采购与Token服务模式，构建“算力-模型-应用”一体化、精细化运营体系，持续提升算力利用效率和Token产出效益。
"""

# ========== 多模型调用 ==========
def call_model(model_key: str, prompt: str) -> str:
    config = MODELS.get(model_key)
    if not config or not config["enabled"]:
        return f"[{config['name'] if config else model_key} 未配置]"
    headers = {"Authorization": f"Bearer {config['api_key']}", "Content-Type": "application/json"}
    payload = {
        "model": config["model_name"],
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.5,
        "max_tokens": 3000
    }
    try:
        resp = requests.post(config["api_url"], json=payload, headers=headers, timeout=60)
        if resp.status_code == 200:
            return resp.json()["choices"][0]["message"]["content"]
        else:
            return f"[{config['name']} 调用失败: {resp.status_code}]"
    except Exception as e:
        return f"[{config['name']} 异常: {e}]"

def multi_model_generate(prompt: str) -> Dict[str, str]:
    results = {}
    with ThreadPoolExecutor(max_workers=3) as executor:
        future_to_model = {}
        for key, config in MODELS.items():
            if config["enabled"]:
                future = executor.submit(call_model, key, prompt)
                future_to_model[future] = config["name"]
        for future in as_completed(future_to_model):
            name = future_to_model[future]
            results[name] = future.result()
    return results

# ========== 解析与合并（增强版） ==========
def parse_briefing_entries(text: str) -> List[Dict]:
    """
    从模型返回的文本中提取新闻条目，支持多种格式：
    - 标准格式：题目：...\n内容：...\n点评：\n1. ...\n2. ...
    - Markdown 格式：**题目：...** 等
    - 无标签的纯文本（尽力提取）
    """
    entries = []
    # 首先尝试按（一）、（二）或空行分割
    blocks = re.split(r'\n\s*\n|（[一二三四五六七八九十]+）', text)
    for block in blocks:
        block = block.strip()
        if not block:
            continue
        
        # 提取标题：优先匹配“题目：”或“**题目：”
        title_match = re.search(r'(?:题目|标题)[：:]\s*(.+?)(?=\n|$)', block)
        if not title_match:
            # 尝试匹配以数字或*开头的行
            lines = block.split('\n')
            for line in lines:
                if '题目' in line or '标题' in line:
                    title_match = re.search(r'[：:]\s*(.+)$', line)
                    if title_match:
                        break
        if not title_match:
            continue
        title = title_match.group(1).strip()
        
        # 提取内容
        content_match = re.search(r'内容[：:]\s*(.+?)(?=\n点评|\n\d+\.|\n*$)', block, re.DOTALL)
        content = content_match.group(1).strip() if content_match else ""
        
        # 提取观点
        points = re.findall(r'\d+\.\s*(.+?)(?=\n\d+\.|\n*$)', block, re.DOTALL)
        points = [p.strip() for p in points[:2]]
        if len(points) < 2:
            points.append("")
        
        entries.append({
            "title": title,
            "content": content,
            "point1": points[0],
            "point2": points[1]
        })
    return entries

def titles_similar(t1: str, t2: str, threshold=0.6) -> bool:
    t1_clean = re.sub(r'[（【】）]', '', t1)
    t2_clean = re.sub(r'[（【】）]', '', t2)
    return SequenceMatcher(None, t1_clean, t2_clean).ratio() >= threshold

def merge_multi_model_outputs(all_outputs: Dict[str, str]) -> str:
    model_entries = {}
    for model_name, text in all_outputs.items():
        entries = parse_briefing_entries(text)
        model_entries[model_name] = entries
        print(f"  解析 {model_name}: {len(entries)} 条")
        if len(entries) == 0:
            # 打印原始文本片段帮助调试
            print(f"    原始文本开头: {text[:200]}...")
    
    all_items = []
    for model, entries in model_entries.items():
        for entry in entries:
            all_items.append((model, entry))
    
    merged = []
    for model, entry in all_items:
        found = False
        for m in merged:
            if titles_similar(m["title"], entry["title"]):
                m["models"][model] = {"point1": entry["point1"], "point2": entry["point2"]}
                found = True
                break
        if not found:
            merged.append({
                "title": entry["title"],
                "content": entry["content"],
                "models": {model: {"point1": entry["point1"], "point2": entry["point2"]}}
            })
    
    common = [item for item in merged if len(item["models"]) >= 2]
    exclusive = [item for item in merged if len(item["models"]) == 1]
    
    output_parts = []
    if common:
        output_parts.append("## 一、共同关注（多个模型一致报道）\n")
        for idx, item in enumerate(common, 1):
            output_parts.append(f"### {idx}. 题目：{item['title']}\n")
            output_parts.append(f"内容：{item['content']}\n")
            output_parts.append("观点对比：\n")
            for model, pts in item["models"].items():
                output_parts.append(f"- **{model}**：\n")
                output_parts.append(f"  1. {pts['point1']}\n")
                output_parts.append(f"  2. {pts['point2']}\n")
            output_parts.append("\n")
    
    if exclusive:
        output_parts.append("## 二、差异报道（单一模型独有视角）\n")
        by_model = {}
        for item in exclusive:
            model = list(item["models"].keys())[0]
            by_model.setdefault(model, []).append(item)
        for model, items in by_model.items():
            output_parts.append(f"### {model} 独家报道\n")
            for idx, item in enumerate(items, 1):
                output_parts.append(f"**{idx}. 题目：{item['title']}**\n")
                output_parts.append(f"内容：{item['content']}\n")
                pts = item["models"][model]
                output_parts.append(f"点评：\n1. {pts['point1']}\n2. {pts['point2']}\n\n")
    
    if not common and not exclusive:
        output_parts.append("今日无符合标准的重磅事件。")
    
    return "\n".join(output_parts)

# ========== 简报生成主函数 ==========
def generate_normal_briefing(candidates_text: str) -> str:
    if not candidates_text.strip():
        return "今日无符合标准的重磅事件。"
    examples = load_selected_examples()
    prompt = f"""你是资深科技主编。请严格模仿以下“历史选中简报”的风格，从下面的候选新闻中精选最重磅的3-5条，输出最终简报。

## 历史风格示例
{examples}

## 今日候选新闻
{candidates_text}

## 输出要求
- 每条格式必须为：
  题目：...\n内容：...\n点评：\n1. ...\n2. ...
- 标题包含核心主体和动作。
- 内容包含时间、具体数字、涉及范围。
- 观点分两点，每点有逻辑链。
- 不要添加任何Markdown标记（如**、*、-等），只输出纯文本。
- 若没有符合的，输出“今日无符合标准的重磅事件”。

请直接输出结果：
"""
    all_outputs = multi_model_generate(prompt)
    for name, content in all_outputs.items():
        print(f"\n===== {name} 原始输出（前300字） =====\n{content[:300]}...\n")
    merged = merge_multi_model_outputs(all_outputs)
    return merged

def generate_feature_briefing(candidates_text: str) -> str:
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
    all_news = []
    for url in RSS_FEEDS:
        all_news.extend(fetch_news_from_feed(url))
    filtered = filter_news(all_news)
    print(f"过滤后保留 {len(filtered)} 条")
    
    if not filtered:
        final_brief = "今日无符合标准的重磅事件。"
    else:
        candidates = generate_candidates(filtered)
        print("候选生成完成，长度:", len(candidates))
        if BRIEF_MODE == "feature":
            final_brief = generate_feature_briefing(candidates)
        else:
            final_brief = generate_normal_briefing(candidates)
    
    today_str = datetime.now().strftime("%Y年%m月%d日")
    output = f"简报\n📰 科技新闻简报 · {today_str}\n━━━━━━━━━━━━━━━━━━━━\n\n{final_brief}\n━━━━━━━━━━━━━━━━━━━━\n生成时间：{datetime.now().strftime('%H:%M:%S')}\n🤖 智能体自动生成"
    send_to_feishu(output)
    print("简报生成完成")

if __name__ == "__main__":
    main()
