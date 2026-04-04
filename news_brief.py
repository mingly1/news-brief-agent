#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
每日科技新闻简报智能体（领导偏好版）
- 聚焦中美欧博弈、科技巨头、Token经济
- 自动过滤地方发展、普通产品、论文等噪音
- 监控Token定价页面变化
- 多模型生成 + 合并对比
- 飞书推送 + 历史去重
"""

import feedparser
import requests
import json
import os
import re
import hashlib
from datetime import datetime, timedelta
from typing import List, Dict
from difflib import SequenceMatcher
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlparse

# ========== 配置区域 ==========

# 信源池（信号源 + 噪音源）
SOURCE_POOLS = {
    "signal_pool": [
        # 国内高频线索池
        "https://rsshub.rssforever.com/wallstreetcn/live",
        "https://rsshub.rssforever.com/cls/telegraph",
        "https://hub.slarker.me/wallstreetcn/live",
        "https://hub.slarker.me/cls/telegraph",
        # 巨头官方/高信号池
        "https://openai.com/news/rss.xml",
        "https://blogs.microsoft.com/ai/feed/",
        "https://ai.meta.com/blog/feed/",
        "https://blogs.nvidia.com/feed/",
        "https://nvidianews.nvidia.com/rss.xml",
        "https://deepmind.google/blog/rss.xml",
        "https://www.spacex.com/rss.xml",
        # 国内大厂官方
        "https://damo.alibaba.com/rss",
        "https://www.huawei.com/cn/rss",
        # 政策与规则
        "https://www.whitehouse.gov/feed/",
        "https://www.miit.gov.cn/rss/rss.xml",
        "https://www.miit.gov.cn/rss/zcwj.xml",
        "http://www.caict.ac.cn/rss/rss.xml",
    ],
    "noise_pool": [
        "https://www.qbitai.com/feed",
        "https://www.jiqizhixin.com/feed",
        "https://arxiv.org/rss/cs.AI",
        "https://techcrunch.com/tag/artificial-intelligence/feed/",
        "https://rsshub.rssforever.com/finance/sina/fast",
        "https://hub.slarker.me/finance/sina/fast",
    ]
}

RSS_FEEDS = SOURCE_POOLS["signal_pool"] + SOURCE_POOLS["noise_pool"]

# 重要实体（用于加分）
IMPORTANT_ENTITIES = [
    "openai", "microsoft", "google", "alphabet", "meta", "amazon", "aws",
    "nvidia", "anthropic", "spacex", "xai",
    "阿里", "阿里云", "百度", "腾讯", "腾讯云", "华为", "华为云", "字节", "火山引擎"
]

# 领导关注的主线（关键词）
LANE_KEYWORDS = {
    "restriction": [
        "出口管制", "限制", "禁令", "实体清单", "审查", "制裁", "投资审查",
        "云算力限制", "对华", "卡脖子", "restriction", "export control",
        "sanction", "entity list", "blacklist", "screening", "ban", "curb"
    ],
    "infra": [
        "算力", "数据中心", "智算中心", "capex", "capital expenditure", "gpu cluster",
        "cluster", "ai factory", "超算", "超节点", "1gw", "液冷", "电力", "变压器",
        "turbine", "训练集群", "推理集群", "机房", "园区"
    ],
    "token": [
        "token", "tokens", "pricing", "price", "api pricing", "计费", "涨价", "降价",
        "推理成本", "输入token", "输出token", "上下文窗口", "context window",
        "缓存计费", "storage pricing", "百炼", "模型定价"
    ],
    "security": [
        "国家安全", "供应链风险", "国防部", "五角大楼", "军事用途", "平台控制权",
        "智能体安全", "ai攻击", "自动化攻击", "认知战", "数据主权",
        "national security", "security risk", "pentagon", "military"
    ],
    "entry": [
        "浏览器", "眼镜", "agent", "助手", "操作系统", "入口", "手机", "os"
    ],
    "robotics": [
        "机器人", "具身智能", "physical ai", "world model", "人形机器人"
    ]
}

# 噪音关键词（出现则大幅降分）
NOISE_KEYWORDS = [
    "论文", "benchmark", "测评", "评测", "小版本", "更新", "体验",
    "demo", "演示", "开源项目", "种子轮", "天使轮", "小游戏", "消费级"
]

# Token定价页监控列表
TOKEN_WATCHLIST = [
    {"name": "OpenAI Pricing", "url": "https://openai.com/pricing", "entity": "OpenAI", "geo": "US"},
    {"name": "Anthropic Pricing", "url": "https://www.anthropic.com/pricing", "entity": "Anthropic", "geo": "US"},
    {"name": "Vertex AI Pricing", "url": "https://cloud.google.com/vertex-ai/generative-ai/pricing", "entity": "Google", "geo": "US"},
    {"name": "Azure OpenAI Pricing", "url": "https://azure.microsoft.com/pricing/details/cognitive-services/openai-service/", "entity": "Microsoft", "geo": "US"},
    {"name": "AWS Bedrock Pricing", "url": "https://aws.amazon.com/bedrock/pricing/", "entity": "Amazon", "geo": "US"},
    {"name": "阿里云价格页", "url": "https://www.aliyun.com/price", "entity": "阿里云", "geo": "China"},
]

API_DIR = "cache"
TOKEN_HASH_FILE = os.path.join(API_DIR, "token_page_hash.json")
PUSHED_HISTORY_FILE = os.path.join(API_DIR, "pushed_history.json")

# API配置
ZHIPU_API_URL = "https://open.bigmodel.cn/api/paas/v4/chat/completions"
ZHIPU_API_KEY = os.environ.get("ZHIPU_API_KEY")
DEEPSEEK_API_KEY = os.environ.get("DEEPSEEK_API_KEY")
QWEN_API_KEY = os.environ.get("QWEN_API_KEY")
FEISHU_WEBHOOK = os.environ.get("FEISHU_WEBHOOK")
BRIEF_MODE = os.environ.get("BRIEF_MODE", "normal")
MAX_NEWS_COUNT = 12

# 多模型配置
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

# ========== 辅助函数 ==========
def ensure_cache_dir():
    os.makedirs(API_DIR, exist_ok=True)

def load_json(path: str, default):
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    return default

def save_json(path: str, data):
    ensure_cache_dir()
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def normalize_text(article: Dict) -> str:
    return f"{article.get('title', '')} {article.get('summary', '')}".lower()

def contains_any(text: str, keywords: List[str]) -> bool:
    return any(str(k).lower() in text for k in keywords)

def detect_lane(article: Dict) -> str:
    text = normalize_text(article)
    for lane, kws in LANE_KEYWORDS.items():
        if contains_any(text, kws):
            return lane
    return "noise"

def detect_entity(article: Dict) -> str:
    text = normalize_text(article)
    for entity in IMPORTANT_ENTITIES:
        if entity.lower() in text:
            return entity
    return ""

def detect_geo(article: Dict) -> str:
    text = normalize_text(article)
    us_markers = ["u.s.", "us ", "white house", "pentagon", "bis", "fcc", "美国", "白宫", "五角大楼"]
    eu_markers = ["eu", "european union", "european commission", "欧盟", "欧委会", "欧洲议会"]
    china_markers = ["中国", "china", "工信部", "网信办", "国家数据局", "阿里", "腾讯", "华为", "百度", "字节"]
    if contains_any(text, us_markers):
        return "US"
    if contains_any(text, eu_markers):
        return "EU"
    if contains_any(text, china_markers):
        return "China"
    return "Other"

def source_tier(article: Dict) -> str:
    url = article.get("link", "")
    domain = article.get("source", "")
    if url:
        try:
            domain = urlparse(url).netloc.lower()
        except Exception:
            pass
    official_markers = [
        "whitehouse.gov", "miit.gov.cn", "caict.ac.cn",
        "openai.com", "microsoft.com", "meta.com", "nvidia.com",
        "google.com", "abc.xyz", "amazon.com", "anthropic.com",
        "aliyun.com", "huawei.com"
    ]
    high_signal_markers = [
        "cls.cn", "wallstreetcn.com", "rsshub", "slarker"
    ]
    noise_markers = [
        "qbitai.com", "jiqizhixin.com", "arxiv.org", "techcrunch.com"
    ]
    if any(x in domain for x in official_markers):
        return "official"
    if any(x in domain for x in high_signal_markers):
        return "high_signal"
    if any(x in domain for x in noise_markers):
        return "noise"
    return "general"

def titles_similar(t1: str, t2: str, threshold=0.6) -> bool:
    t1_clean = re.sub(r'[（【】）]', '', t1)
    t2_clean = re.sub(r'[（【】）]', '', t2)
    return SequenceMatcher(None, t1_clean, t2_clean).ratio() >= threshold

# ========== 新闻抓取 ==========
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
            cutoff = datetime.now() - timedelta(days=2)
            if pub_date < cutoff:
                continue
            title = entry.get("title", "").strip()
            summary = re.sub(r"<[^>]+>", "", entry.get("summary", "")).strip()
            link = entry.get("link", "").strip()
            if not title or not link:
                continue
            articles.append({
                "title": title,
                "summary": summary,
                "link": link,
                "source": urlparse(feed_url).netloc,
                "time": pub_date,
                "score": 0
            })
        if articles:
            print(f"  成功从 {feed_url} 获取 {len(articles)} 条")
        return articles
    except Exception as e:
        print(f"  从 {feed_url} 抓取失败: {e}")
        return []

# ========== 领导偏好打分 ==========
def calculate_leader_fit(article: Dict) -> int:
    text = normalize_text(article)
    lane = detect_lane(article)
    entity = detect_entity(article)
    geo = detect_geo(article)
    tier = source_tier(article)
    score = 0
    # 主线权重
    lane_scores = {
        "restriction": 10,
        "token": 9,
        "infra": 8,
        "security": 8,
        "entry": 5,
        "robotics": 4,
        "noise": -10,
    }
    score += lane_scores.get(lane, 0)
    if entity:
        score += 5
    if geo in ["US", "EU"]:
        score += 4
    elif geo == "China":
        score += 2
    # 动作强度
    strong_markers = [
        "限制", "禁令", "审查", "制裁", "实体清单",
        "投资", "收购", "涨价", "降价", "成立", "拆分",
        "capex", "capital expenditure", "1gw", "签署", "pricing",
        "上调", "下调", "数据中心", "token"
    ]
    medium_markers = ["合作", "财报", "扩建", "部署", "接入", "上线", "公告"]
    weak_markers = ["发布", "推出", "升级", "开源", "论文", "benchmark"]
    if contains_any(text, strong_markers):
        score += 5
    elif contains_any(text, medium_markers):
        score += 2
    elif contains_any(text, weak_markers):
        score -= 3
    if tier == "official":
        score += 5
    elif tier == "high_signal":
        score += 2
    elif tier == "noise":
        score -= 4
    if contains_any(text, NOISE_KEYWORDS):
        score -= 8
    return score

def hard_filter(article: Dict) -> bool:
    lane = detect_lane(article)
    geo = detect_geo(article)
    entity = detect_entity(article)
    if lane == "noise":
        return False
    if geo == "Other" and not entity:
        return False
    if geo == "China" and not entity and lane not in ["token", "infra"]:
        return False
    if contains_any(normalize_text(article), NOISE_KEYWORDS):
        return False
    return True

def is_recently_pushed(title: str, history: List[Dict], days: int = 7) -> bool:
    now = datetime.now()
    for item in history:
        try:
            pushed_time = datetime.fromisoformat(item["time"])
        except Exception:
            continue
        if now - pushed_time > timedelta(days=days):
            continue
        if titles_similar(title, item["title"], threshold=0.72):
            return True
    return False

def filter_news(all_articles: List[Dict]) -> List[Dict]:
    history = load_json(PUSHED_HISTORY_FILE, [])
    seen = set()
    filtered = []
    for a in all_articles:
        title = a.get("title", "").strip()
        if not title or title in seen:
            continue
        seen.add(title)
        if is_recently_pushed(title, history):
            continue
        if not hard_filter(a):
            continue
        a["lane"] = detect_lane(a)
        a["entity"] = detect_entity(a)
        a["geo"] = detect_geo(a)
        a["tier"] = source_tier(a)
        a["score"] = calculate_leader_fit(a)
        print(f"  [{a['lane']}] [{a['geo']}] {title[:42]}... 分数：{a['score']}")
        if a["score"] >= 12:
            filtered.append(a)
    filtered.sort(key=lambda x: (-x["score"], -x["time"].timestamp()))
    return filtered[:MAX_NEWS_COUNT]

# ========== Token 页面监控 ==========
def fetch_page_text(url: str) -> str:
    try:
        resp = requests.get(url, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
        if resp.status_code == 200:
            text = re.sub(r"\s+", " ", resp.text)
            return text[:80000]
    except Exception as e:
        print(f"  页面抓取失败 {url}: {e}")
    return ""

def watch_token_pages() -> List[Dict]:
    old_hash = load_json(TOKEN_HASH_FILE, {})
    new_hash = {}
    changes = []
    for page in TOKEN_WATCHLIST:
        text = fetch_page_text(page["url"])
        if not text:
            continue
        digest = hashlib.md5(text.encode("utf-8")).hexdigest()
        new_hash[page["url"]] = digest
        if old_hash.get(page["url"]) and old_hash[page["url"]] != digest:
            changes.append({
                "title": f"{page['entity']} 价格页/计费页内容发生变化",
                "summary": f"{page['name']} 页面发生变化，建议优先核实 token、API、上下文窗口、缓存计费、推理计费等是否调整。",
                "link": page["url"],
                "source": urlparse(page["url"]).netloc,
                "time": datetime.now(),
                "score": 18,
                "lane": "token",
                "entity": page["entity"],
                "geo": page["geo"],
                "tier": "official"
            })
    save_json(TOKEN_HASH_FILE, new_hash)
    return changes

# ========== 生成候选新闻 ==========
def generate_candidates(news_list: List[Dict]) -> str:
    if not ZHIPU_API_KEY:
        return ""
    news_text = ""
    for i, news in enumerate(news_list, 1):
        news_text += f"{i}. 标题：{news['title']}\n   摘要：{news['summary'][:300]}\n   链接：{news['link']}\n\n"
    prompt = f"""你是科技产业与政策分析师。请从以下新闻中生成候选简报条目，优先保留以下几类：
1. 美欧对华限制、审查、禁令、规则动作
2. 科技巨头数据中心、算力、资本开支、基础设施扩张
3. token/API/云服务价格与经营体系变化
4. AI安全、平台控制权、军民两用边界

请跳过以下类型：
- 普通产品发布
- 模型小版本升级
- 国内小公司融资
- 论文、benchmark、开源更新
- 一般合作且无产业控制权含义

每条严格按以下格式输出，不要加Markdown：

（一）【分类标签】题目：新闻标题
内容：2-3句话概括新闻核心事实，必须包含时间、主体、动作、具体数字、影响范围。
点评：
1. 第一个观点：侧重产业趋势、控制权变化、基础设施或商业模式调整
2. 第二个观点：侧重企业战略、资本开支、规则影响或经营逻辑变化

如果新闻不重要，直接输出“（X）跳过”。

以下是新闻列表：

{news_text}

请直接输出结果，不要有任何额外说明。"""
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
        # 默认模板（阿里涨价篇）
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

# ========== 解析与合并 ==========
def parse_briefing_entries(text: str) -> List[Dict]:
    entries = []
    blocks = re.split(r'\n\s*\n|（[一二三四五六七八九十]+）', text)
    for block in blocks:
        block = block.strip()
        if not block:
            continue
        title_match = re.search(r'(?:题目|标题)[：:]\s*(.+?)(?=\n|$)', block)
        if not title_match:
            continue
        title = title_match.group(1).strip()
        content_match = re.search(r'内容[：:]\s*(.+?)(?=\n点评|\n\d+\.|\n*$)', block, re.DOTALL)
        content = content_match.group(1).strip() if content_match else ""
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

def merge_multi_model_outputs(all_outputs: Dict[str, str]) -> str:
    model_entries = {}
    for model_name, text in all_outputs.items():
        entries = parse_briefing_entries(text)
        model_entries[model_name] = entries
        print(f"  解析 {model_name}: {len(entries)} 条")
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

def save_push_history(final_brief: str):
    history = load_json(PUSHED_HISTORY_FILE, [])
    titles = re.findall(r"题目[：:](.+)", final_brief)
    now_str = datetime.now().isoformat()
    for title in titles:
        title = title.strip()
        if title:
            history.append({"title": title, "time": now_str})
    # 只保留近14天
    trimmed = []
    now = datetime.now()
    for item in history:
        try:
            t = datetime.fromisoformat(item["time"])
        except Exception:
            continue
        if now - t <= timedelta(days=14):
            trimmed.append(item)
    save_json(PUSHED_HISTORY_FILE, trimmed)

# ========== 主流程 ==========
def main():
    ensure_cache_dir()
    print(f"[{datetime.now()}] 开始生成简报，模式：{BRIEF_MODE}")

    all_news = []
    for url in RSS_FEEDS:
        all_news.extend(fetch_news_from_feed(url))

    token_changes = watch_token_pages()
    if token_changes:
        print(f"发现 {len(token_changes)} 条 token 页面变化")
        all_news.extend(token_changes)

    save_json(os.path.join(API_DIR, "raw_news.json"), [
        {**x, "time": x["time"].isoformat() if isinstance(x["time"], datetime) else str(x["time"])}
        for x in all_news
    ])

    filtered = filter_news(all_news)
    print(f"过滤后保留 {len(filtered)} 条")
    save_json(os.path.join(API_DIR, "filtered_news.json"), [
        {**x, "time": x["time"].isoformat() if isinstance(x["time"], datetime) else str(x["time"])}
        for x in filtered
    ])

    if not filtered:
        final_brief = "今日无符合标准的重磅事件。"
    else:
        candidates = generate_candidates(filtered)
        print("候选生成完成，长度:", len(candidates))
        save_json(os.path.join(API_DIR, "candidates_text.json"), {"text": candidates})
        if BRIEF_MODE == "feature":
            final_brief = generate_feature_briefing(candidates)
        else:
            final_brief = generate_normal_briefing(candidates)

    today_str = datetime.now().strftime("%Y年%m月%d日")
    output = f"简报\n📰 科技新闻简报 · {today_str}\n━━━━━━━━━━━━━━━━━━━━\n\n{final_brief}\n━━━━━━━━━━━━━━━━━━━━\n生成时间：{datetime.now().strftime('%H:%M:%S')}\n🤖 智能体自动生成"
    send_to_feishu(output)
    save_push_history(final_brief)
    print("简报生成完成")

if __name__ == "__main__":
    main()
