#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
每日AI新闻简报智能体（领导偏好优化终版）
核心特点：
1. 主题硬过滤：美欧对华限制 / 科技巨头算力基建 / token经营化 / AI安全
2. 选题原则：重要性（企业战略、产业趋势）优先于时效性
3. 新增专题网页抓取：C114 / 猫目 / 科创板日报 / 财联社 / 财新科技 / IT之家AI
4. 新增 token 价格页变更监控
5. 新增近7天已推送去重
6. 新增“核心池+候补池”，避免最终发布新闻量过少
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
from urllib.parse import urlparse, urljoin

try:
    from bs4 import BeautifulSoup
except ImportError:
    raise ImportError("请先安装 beautifulsoup4：pip install beautifulsoup4")

# ========== 配置区域 ==========
##更新、添加信源
SOURCE_POOLS = {
    "signal_pool": [
        # 国内高频线索池
        "https://rsshub.rssforever.com/wallstreetcn/live",
        "https://rsshub.rssforever.com/cls/telegraph",
        "https://hub.slarker.me/wallstreetcn/live",
        "https://hub.slarker.me/cls/telegraph",

        # 政策与规则
        "https://www.whitehouse.gov/feed/",
        "https://www.miit.gov.cn/rss/rss.xml",
        "https://www.miit.gov.cn/rss/zcwj.xml",
        "http://www.caict.ac.cn/rss/rss.xml",

        # 巨头官方/高信号池
        "https://openai.com/news/rss.xml",
        "https://blogs.microsoft.com/ai/feed/",
        "https://ai.meta.com/blog/feed/",
        "https://blogs.nvidia.com/feed/",
        "https://nvidianews.nvidia.com/rss.xml",
        "https://deepmind.google/blog/rss.xml",
        "https://www.spacex.com/rss.xml",
        "https://damo.alibaba.com/rss",
        "https://www.huawei.com/cn/rss",
    ],
    "web_signal_pool": [
        {"name": "C114 AI", "url": "https://www.c114.com.cn/ai/"},
        {"name": "猫目新闻", "url": "https://maomu.com/news"},
        {"name": "科创板日报AI", "url": "https://www.chinastarmarket.cn/subject/1321"},
        {"name": "财联社AI", "url": "https://www.cls.cn/subject/1321"},
        {"name": "财新科技", "url": "https://www.caixin.com/tech/"},
        {"name": "IT之家AI", "url": "https://next.ithome.com/ai"},
    ],
    "noise_pool": [
        "https://rsshub.rssforever.com/finance/sina/fast",
        "https://hub.slarker.me/finance/sina/fast",
        "https://www.qbitai.com/feed",
        "https://www.jiqizhixin.com/feed",
        "https://arxiv.org/rss/cs.AI",
        "https://techcrunch.com/tag/artificial-intelligence/feed/",
    ]
}

RSS_FEEDS = SOURCE_POOLS["signal_pool"] + SOURCE_POOLS["noise_pool"]
WEB_SIGNAL_SOURCES = SOURCE_POOLS["web_signal_pool"]

IMPORTANT_ENTITIES = [
    "openai", "microsoft", "google", "alphabet", "meta", "amazon", "aws",
    "nvidia", "anthropic", "spacex", "xai",
    "阿里", "阿里云", "百度", "腾讯", "腾讯云", "华为", "华为云", "字节", "火山引擎"
]
##更新词汇
LANE_KEYWORDS = {
    "restriction": [
        "出口管制", "限制", "禁令", "实体清单", "审查", "制裁", "投资审查",
        "云算力限制", "对华", "卡脖子", "restriction", "export control",
        "sanction", "entity list", "blacklist", "screening", "ban", "curb"
    ],
    "infra": [
        "算力", "数据中心", "智算中心", "capex", "capital expenditure", "gpu cluster",
        "cluster", "ai factory", "超算", "超节点", "1gw", "液冷", "电力", "变压器",
        "turbine", "训练集群", "推理集群", "机房", "园区", "token事业群", "事业群"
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

NOISE_KEYWORDS = [
    "论文", "benchmark", "测评", "评测", "小版本", "体验", "demo", "演示",
    "开源项目", "种子轮", "天使轮", "小游戏", "消费级", "论文发表于", "arxiv"
]

TOKEN_WATCHLIST = [
    {"name": "OpenAI Pricing", "url": "https://openai.com/pricing", "entity": "OpenAI", "geo": "US"},
    {"name": "Anthropic Pricing", "url": "https://www.anthropic.com/pricing", "entity": "Anthropic", "geo": "US"},
    {"name": "Vertex AI Pricing", "url": "https://cloud.google.com/vertex-ai/generative-ai/pricing", "entity": "Google", "geo": "US"},
    {"name": "Azure OpenAI Pricing", "url": "https://azure.microsoft.com/pricing/details/cognitive-services/openai-service/", "entity": "Microsoft", "geo": "US"},
    {"name": "AWS Bedrock Pricing", "url": "https://aws.amazon.com/bedrock/pricing/", "entity": "Amazon", "geo": "US"},
    {"name": "阿里云价格页", "url": "https://www.aliyun.com/price", "entity": "阿里云", "geo": "China"},
]

# 发布数量控制
MIN_PUBLISH_COUNT = 5
MAX_PUBLISH_COUNT = 8

LANE_QUOTA = {
    "restriction": 1,
    "infra": 1,
    "token": 1,
    "security": 1,  # 若不足，可由 entry/robotics 补
}

##更新模型的API配置
# API配置
ZHIPU_API_URL = "https://open.bigmodel.cn/api/paas/v4/chat/completions"
ZHIPU_API_KEY = os.environ.get("ZHIPU_API_KEY")
DEEPSEEK_API_KEY = os.environ.get("DEEPSEEK_API_KEY")
QWEN_API_KEY = os.environ.get("QWEN_API_KEY")
FEISHU_WEBHOOK = os.environ.get("FEISHU_WEBHOOK")
BRIEF_MODE = os.environ.get("BRIEF_MODE", "normal")

CACHE_DIR = "cache"
TOKEN_HASH_FILE = os.path.join(CACHE_DIR, "token_page_hash.json")
PUSHED_HISTORY_FILE = os.path.join(CACHE_DIR, "pushed_history.json")
RAW_NEWS_FILE = os.path.join(CACHE_DIR, "raw_news.json")
FILTERED_NEWS_FILE = os.path.join(CACHE_DIR, "filtered_news.json")
CANDIDATES_FILE = os.path.join(CACHE_DIR, "candidates_text.json")

##丰富模型，更新
MODELS = {
    "zhipu": {
        "name": "智谱GLM-4-Flash",
        "api_url": "https://open.bigmodel.cn/api/paas/v4/chat/completions",
        "api_key": ZHIPU_API_KEY,
        "model_name": "glm-4-flash",
        "enabled": bool(ZHIPU_API_KEY)
    },
    # "deepseek": {
    #     "name": "DeepSeek-V3",
    #     "api_url": "https://api.deepseek.com/v1/chat/completions",
    #     "api_key": DEEPSEEK_API_KEY,
    #     "model_name": "deepseek-chat",
    #     "enabled": bool(DEEPSEEK_API_KEY)
    # },
    "qwen": {
        "name": "通义千问",
        "api_url": "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
        "api_key": QWEN_API_KEY,
        "model_name": "qwen-turbo",
        "enabled": bool(QWEN_API_KEY)
    }
}

# ========== 通用工具 ==========
def ensure_cache_dir():
    os.makedirs(CACHE_DIR, exist_ok=True)

def load_json(path: str, default):
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    return default

def save_json(path: str, data):
    ensure_cache_dir()
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def safe_time_str(v):
    if isinstance(v, datetime):
        return v.isoformat()
    return str(v)

def normalize_text(article: Dict) -> str:
    return f"{article.get('title', '')} {article.get('summary', '')}".lower()

def contains_any(text: str, keywords: List[str]) -> bool:
    return any(str(k).lower() in text for k in keywords)

def titles_similar(t1: str, t2: str, threshold=0.6) -> bool:
    t1_clean = re.sub(r"[（【】）\[\]\(\)\s]+", "", t1.lower())
    t2_clean = re.sub(r"[（【】）\[\]\(\)\s]+", "", t2.lower())
    return SequenceMatcher(None, t1_clean, t2_clean).ratio() >= threshold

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
    source = article.get("source", "").lower()
    domain = source

    if url:
        try:
            domain = urlparse(url).netloc.lower()
        except Exception:
            pass

    official_markers = [
        "whitehouse.gov", "miit.gov.cn", "caict.ac.cn", "openai.com", "microsoft.com",
        "meta.com", "nvidia.com", "google.com", "abc.xyz", "amazon.com", "anthropic.com",
        "aliyun.com", "huawei.com", "spacex.com", "azure.microsoft.com", "aws.amazon.com",
        "cloud.google.com"
    ]
    high_signal_markers = [
        "cls.cn", "wallstreetcn.com", "rsshub", "slarker", "caixin.com",
        "chinastarmarket.cn", "c114.com.cn", "chinastarmarket", "ithome.com"
    ]
    noise_markers = ["qbitai.com", "jiqizhixin.com", "arxiv.org", "techcrunch.com"]

    if any(x in domain for x in official_markers):
        return "official"
    if any(x in domain for x in high_signal_markers) or source in ["财联社ai", "科创板日报ai", "财新科技", "c114 ai"]:
        return "high_signal"
    if any(x in domain for x in noise_markers):
        return "noise"
    return "general"
##增加信源
def extract_title_candidates(soup: BeautifulSoup, source_name: str):
    selectors_map = {
        "C114 AI": [
            "div.list li a", "div.bd ul li a", "div.news-list a", "a"
        ],
        "猫目新闻": [
            "div.news-list a", "div.list a", "article a", "a"
        ],
        "科创板日报AI": [
            "div.subject-content a", "div.news-list a", "a"
        ],
        "财联社AI": [
            "div.subject-content a", "div.news-list a", "a"
        ],
        "财新科技": [
            "div.content a", "div.list a", "a"
        ],
        "IT之家AI": [
            "div.news-list a", "ul.list a", "a"
        ]
    }
    selectors = selectors_map.get(source_name, ["a"])

    candidates = []
    for selector in selectors:
        for a in soup.select(selector):
            href = a.get("href")
            title = a.get_text(" ", strip=True)
            if href and title:
                candidates.append((title, href))
    return candidates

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

def fetch_news_from_web_source(source: Dict) -> List[Dict]:
    try:
        resp = requests.get(
            source["url"],
            timeout=15,
            headers={"User-Agent": "Mozilla/5.0"}
        )
        if resp.status_code != 200:
            return []

        soup = BeautifulSoup(resp.text, "html.parser")
        raw_candidates = extract_title_candidates(soup, source["name"])
        articles = []

        for title, href in raw_candidates:
            title = re.sub(r"\s+", " ", title).strip()
            if len(title) < 8:
                continue

            if href.startswith("javascript:") or href.startswith("#"):
                continue

            full_url = urljoin(source["url"], href)

            if any(x in title.lower() for x in ["登录", "注册", "首页", "更多", "下一页", "专题", "广告"]):
                continue

            source_domain = urlparse(source["url"]).netloc
            article_domain = urlparse(full_url).netloc
            if article_domain and source_domain not in article_domain:
                if source_domain.split(":")[0] not in article_domain:
                    continue

            articles.append({
                "title": title,
                "summary": "",
                "link": full_url,
                "source": source["name"],
                "time": datetime.now(),
                "score": 0
            })

        dedup = []
        seen = set()
        for item in articles:
            key = (item["title"], item["link"])
            if key not in seen:
                seen.add(key)
                dedup.append(item)

        if dedup:
            print(f"  成功从网页源 {source['name']} 获取 {len(dedup)} 条")
        return dedup[:30]

    except Exception as e:
        print(f"  网页源抓取失败 {source['name']}: {e}")
        return []

# ========== token 页面监控 ==========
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
                "summary": f"{page['name']} 页面内容发生变化，建议重点核实 token、API、上下文窗口、缓存计费、推理计费等是否调整。",
                "link": page["url"],
                "source": urlparse(page["url"]).netloc,
                "time": datetime.now(),
                "score": 999,
                "importance_score": 99,
                "freshness_score": 3,
                "lane": "token",
                "entity": page["entity"],
                "geo": page["geo"],
                "tier": "official"
            })

    save_json(TOKEN_HASH_FILE, new_hash)
    return changes

# ========== 重要性与时效性 ==========
def calculate_importance_score(article: Dict) -> int:
    """
    重要性优先：
    1. 是否反映企业战略
    2. 是否反映产业趋势
    3. 是否涉及控制权/规则/基础设施/token经营
    4. 是否为头部主体的大动作
    """
    text = normalize_text(article)
    lane = detect_lane(article)
    entity = detect_entity(article)
    geo = detect_geo(article)
    tier = source_tier(article)

    score = 0

    lane_scores = {
        "restriction": 12,
        "token": 11,
        "infra": 10,
        "security": 10,
        "entry": 6,
        "robotics": 5,
        "noise": -10,
    }
    score += lane_scores.get(lane, 0)

    if entity:
        score += 6

    if geo in ["US", "EU"]:
        score += 4
    elif geo == "China":
        score += 2
##丰富词
    strategic_markers = [
        "capex", "capital expenditure", "数据中心", "gw", "投资", "收购",
        "成立事业群", "涨价", "降价", "pricing", "token", "tokens",
        "限制", "禁令", "审查", "实体清单", "制裁", "规则", "法案",
        "大模型服务", "云服务", "基础设施", "电力", "液冷", "变压器"
    ]
    trend_markers = [
        "训练", "推理", "集群", "园区", "能源", "供水", "计费", "缓存",
        "上下文窗口", "平台控制权", "供应链风险", "国家安全", "经营", "成本"
    ]
    weak_markers = [
        "发布", "推出", "升级", "demo", "演示", "benchmark", "论文"
    ]

    if contains_any(text, strategic_markers):
        score += 6
    if contains_any(text, trend_markers):
        score += 4
    if contains_any(text, weak_markers):
        score -= 4

    if tier == "official":
        score += 4
    elif tier == "high_signal":
        score += 2
    elif tier == "noise":
        score -= 3

    if contains_any(text, NOISE_KEYWORDS):
        score -= 10

    return score

def calculate_freshness_score(article: Dict) -> int:
    """
    时效性只作辅助，不主导入选。
    """
    now = datetime.now()
    pub_time = article.get("time", now)
    delta = now - pub_time

    if delta <= timedelta(hours=6):
        return 3
    elif delta <= timedelta(hours=24):
        return 2
    elif delta <= timedelta(hours=48):
        return 1
    else:
        return 0

def calculate_leader_fit(article: Dict) -> int:
    importance = calculate_importance_score(article)
    freshness = calculate_freshness_score(article)
    total = importance * 10 + freshness
    article["importance_score"] = importance
    article["freshness_score"] = freshness
    return total

# ========== 硬过滤 ==========
def hard_filter(article: Dict) -> bool:
    lane = detect_lane(article)
    geo = detect_geo(article)
    entity = detect_entity(article)
    text = normalize_text(article)

    if lane == "noise":
        return False

    if contains_any(text, NOISE_KEYWORDS):
        return False

    if geo == "Other" and not entity:
        return False

    if geo == "China" and not entity and lane not in ["token", "infra"]:
        return False

    return True

def is_recently_pushed(article: Dict, history: List[Dict], days: int = 5) -> bool:
    """
    放宽去重：
    1. 优先按链接去重
    2. 标题相似度提高到 0.86
    3. 只有同一lane且同一主体时，才视为重复
    """
    now = datetime.now()
    title = article.get("title", "")
    link = article.get("link", "")
    lane = article.get("lane", detect_lane(article))
    entity = article.get("entity", detect_entity(article))

    for item in history:
        try:
            pushed_time = datetime.fromisoformat(item["time"])
        except Exception:
            continue

        if now - pushed_time > timedelta(days=days):
            continue

        if link and item.get("link") == link:
            return True

        if item.get("lane") == lane and item.get("entity") == entity:
            if titles_similar(title, item.get("title", ""), threshold=0.86):
                return True

    return False

def filter_news(all_articles: List[Dict]) -> List[Dict]:
    history = load_json(PUSHED_HISTORY_FILE, [])
    seen = set()

    core_pool = []      # 高重要性
    reserve_pool = []   # 中高重要性候补

    for a in all_articles:
        title = a.get("title", "").strip()
        if not title or title in seen:
            continue
        seen.add(title)

        if not hard_filter(a):
            continue

        a["lane"] = detect_lane(a)
        a["entity"] = detect_entity(a)
        a["geo"] = detect_geo(a)
        a["tier"] = source_tier(a)

        if is_recently_pushed(a, history):
            continue

        a["score"] = calculate_leader_fit(a)
        a["importance_score"] = a.get("importance_score", calculate_importance_score(a))
        a["freshness_score"] = a.get("freshness_score", calculate_freshness_score(a))

        print(
            f"  [{a['lane']}] [{a['geo']}] "
            f"{title[:42]}... "
            f"importance={a['importance_score']} "
            f"freshness={a['freshness_score']} "
            f"total={a['score']}"
        )

        if a["importance_score"] >= 12:
            core_pool.append(a)
        elif a["importance_score"] >= 9:
            reserve_pool.append(a)

    sort_key = lambda x: (
        -x["importance_score"],
        -x["freshness_score"],
        -x["score"],
        -x["time"].timestamp()
    )
    core_pool.sort(key=sort_key)
    reserve_pool.sort(key=sort_key)

    selected = []
    used_titles = set()

    def pick_from_pool(pool, lane, count):
        picked = 0
        for item in pool:
            if item["title"] in used_titles:
                continue
            if item["lane"] == lane:
                selected.append(item)
                used_titles.add(item["title"])
                picked += 1
                if picked >= count:
                    break

    for lane, quota in LANE_QUOTA.items():
        pick_from_pool(core_pool, lane, quota)

    # security 不足时，用 entry / robotics 兜底
    if sum(1 for x in selected if x["lane"] == "security") < LANE_QUOTA.get("security", 0):
        for fallback_lane in ["entry", "robotics"]:
            pick_from_pool(core_pool, fallback_lane, 1)
            if sum(1 for x in selected if x["lane"] in ["security", "entry", "robotics"]) >= 1:
                break

    # 再补充核心池直到达到最小发布量
    for item in core_pool:
        if item["title"] not in used_titles and len(selected) < MIN_PUBLISH_COUNT:
            selected.append(item)
            used_titles.add(item["title"])

    # 如果还不够，再从候补池补
    for item in reserve_pool:
        if item["title"] not in used_titles and len(selected) < MIN_PUBLISH_COUNT:
            selected.append(item)
            used_titles.add(item["title"])

    # 已经够了，但还没到上限，可适度补充
    for item in core_pool + reserve_pool:
        if item["title"] not in used_titles and len(selected) < MAX_PUBLISH_COUNT:
            selected.append(item)
            used_titles.add(item["title"])

    selected.sort(key=sort_key)
    return selected[:MAX_PUBLISH_COUNT]

# ========== 生成候选新闻 ==========
def generate_candidates(news_list: List[Dict]) -> str:
    if not ZHIPU_API_KEY:
        return ""

    news_text = ""
    for i, news in enumerate(news_list, 1):
        news_text += (
            f"{i}. 标题：{news['title']}\n"
            f"   摘要：{news['summary'][:350]}\n"
            f"   链接：{news['link']}\n"
            f"   标签：lane={news.get('lane','')} geo={news.get('geo','')} entity={news.get('entity','')} "
            f"importance={news.get('importance_score',0)} freshness={news.get('freshness_score',0)} score={news.get('score',0)}\n\n"
        )

    prompt = f"""你是科技产业与政策分析师。请从以下新闻中生成候选简报条目。

选题原则：
重要性优先于时效性。优先保留能反映企业战略、产业趋势、控制权变化、基础设施重构、token经营化的典型事件；不要因为新闻较新就优先保留普通产品更新。

优先保留以下几类：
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
    payload = {
        "model": "glm-4-flash",
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.4,
        "max_tokens": 4000
    }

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
        return """
题目：阿里等企业上调AI算力存储token价格
内容：3月18日，阿里云官网发布《AI算力、存储等产品调价公告》，明确将于2026年4月18日起对全球范围内的AI算力、高性能文件存储等服务价格进行调整，旨在应对全球AI需求爆发与供应链成本上涨双重压力。平头哥真武810E等算力卡相关服务价格将上涨5%-34%，调价范围涵盖云服务器、智能计算灵骏、人工智能平台PAI、云数据库、数据传输服务、大模型服务平台百炼等全栈云产品。
点评：
1. 云计算行业正向利润优先、价值优先阶段发展，AI智能体带动Token消耗激增，底层算力需求持续扩大。
2. Token精细化运营能力正成为AI市场竞争关键，云厂商正把高算力与高价值场景更紧密绑定。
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
    blocks = re.split(r"\n\s*\n|（[一二三四五六七八九十]+）", text)

    for block in blocks:
        block = block.strip()
        if not block:
            continue

        title_match = re.search(r"(?:题目|标题)[：:]\s*(.+?)(?=\n|$)", block)
        if not title_match:
            lines = block.split("\n")
            for line in lines:
                if "题目" in line or "标题" in line:
                    title_match = re.search(r"[：:]\s*(.+)$", line)
                    if title_match:
                        break
        if not title_match:
            continue

        title = title_match.group(1).strip()
        content_match = re.search(r"内容[：:]\s*(.+?)(?=\n点评|\n\d+\.|\n*$)", block, re.DOTALL)
        content = content_match.group(1).strip() if content_match else ""

        points = re.findall(r"\d+\.\s*(.+?)(?=\n\d+\.|\n*$)", block, re.DOTALL)
        points = [p.strip() for p in points[:2]]
        while len(points) < 2:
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
        if len(entries) == 0:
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
        output_parts.append("一、共同关注\n")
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
        output_parts.append("二、差异报道\n")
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

    total_count = len(common) + len(exclusive)
    if total_count < MIN_PUBLISH_COUNT:
        longest_model = max(all_outputs.items(), key=lambda x: len(x[1]) if x[1] else 0)
        return longest_model[1] if longest_model[1].strip() else "\n".join(output_parts)

    if not common and not exclusive:
        output_parts.append("今日无符合标准的重磅事件。")

    return "\n".join(output_parts)

# ========== 简报生成主函数 ==========
def generate_normal_briefing(candidates_text: str) -> str:
    if not candidates_text.strip():
        return "今日无符合标准的重磅事件。"

    examples = load_selected_examples()
    prompt = f"""你是资深人工智能研究专家。请严格模仿以下历史选中简报的风格，从下面的候选新闻中精选最重磅的5-8条；若当天高质量候选不足5条，可输出3-4条，但应尽量保证信息量。

## 历史风格示例
{examples}

## 今日候选新闻
{candidates_text}

## 输出要求
- 每条格式必须为：
  题目：...
  内容：...
  新闻链接：...
  点评：
  1. ...
  2. ...
- 标题包含核心主体和动作。
- 内容包含时间、具体数字、涉及范围。
- 观点分两点，每点有逻辑链。
- 重要性优先于时效性，优先选择能反映企业战略、产业趋势、控制权变化、token经营化、基础设施重构的典型事件。
- 在重要性相近时，再考虑时效性；不要因为新闻较新就删去更有战略含义的新闻。
- 不要添加任何Markdown标记（如**、*、-等），只输出纯文本。
- 优先保留：美欧限制、科技巨头算力基建、token价格与经营、AI安全控制权。
- 若没有符合的，输出“今日无符合标准的重磅事件”。

请直接输出结果："""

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

# ========== 历史记录 ==========
def save_push_history(final_brief: str, selected_items: List[Dict] = None):
    history = load_json(PUSHED_HISTORY_FILE, [])
    now_str = datetime.now().isoformat()

    if selected_items:
        for item in selected_items:
            history.append({
                "title": item.get("title", "").strip(),
                "link": item.get("link", ""),
                "lane": item.get("lane", ""),
                "entity": item.get("entity", ""),
                "time": now_str
            })
    else:
        titles = re.findall(r"题目[：:](.+)", final_brief)
        for title in titles:
            title = title.strip()
            if title:
                history.append({
                    "title": title,
                    "link": "",
                    "lane": "",
                    "entity": "",
                    "time": now_str
                })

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

    # 1. 抓 RSS
    for url in RSS_FEEDS:
        all_news.extend(fetch_news_from_feed(url))

    # 2. 抓网页专题源
    for source in WEB_SIGNAL_SOURCES:
        all_news.extend(fetch_news_from_web_source(source))

    # 3. token 页面变化监控
    token_changes = watch_token_pages()
    if token_changes:
        print(f"发现 {len(token_changes)} 条 token 页面变化")
        all_news.extend(token_changes)

    # 4. 保存原始数据
    save_json(RAW_NEWS_FILE, [
        {**x, "time": safe_time_str(x["time"])} for x in all_news
    ])

    # 5. 过滤
    filtered = filter_news(all_news)
    print(f"过滤后保留 {len(filtered)} 条")

    save_json(FILTERED_NEWS_FILE, [
        {**x, "time": safe_time_str(x["time"])} for x in filtered
    ])

    # 6. 生成候选
    if not filtered:
        final_brief = "今日无符合标准的重磅事件。"
    else:
        candidates = generate_candidates(filtered)
        print("候选生成完成，长度:", len(candidates))
        save_json(CANDIDATES_FILE, {"text": candidates})

        if BRIEF_MODE == "feature":
            final_brief = generate_feature_briefing(candidates)
        else:
            final_brief = generate_normal_briefing(candidates)

    # 7. 飞书推送
    today_str = datetime.now().strftime("%Y年%m月%d日")
    output = (
        f"简报\n📰 科技新闻简报 · {today_str}\n"
        f"━━━━━━━━━━━━━━━━━━━━\n\n"
        f"{final_brief}\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"生成时间：{datetime.now().strftime('%H:%M:%S')}\n"
        f"🤖 智能体自动生成"
    )

    send_to_feishu(output)
    save_push_history(final_brief, filtered[:MAX_PUBLISH_COUNT])
    print("简报生成完成")

if __name__ == "__main__":
    main()

