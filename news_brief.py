#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import os
import re
import json
import hashlib
import argparse
from pathlib import Path
from datetime import datetime, timedelta
from typing import List, Dict, Any
from urllib.parse import urlparse, urljoin
from difflib import SequenceMatcher
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests
import feedparser
from openpyxl import Workbook
from openpyxl.utils import get_column_letter

try:
    from bs4 import BeautifulSoup
    BS4_AVAILABLE = True
except ImportError:
    BeautifulSoup = None
    BS4_AVAILABLE = False


# =========================
# 基础配置
# =========================
BASE_DIR = Path(__file__).resolve().parent
CACHE_DIR = BASE_DIR / "debug_output"
CACHE_DIR.mkdir(exist_ok=True)

TOKEN_HASH_FILE = CACHE_DIR / "token_page_hash.json"
PUSHED_HISTORY_FILE = CACHE_DIR / "pushed_history.json"
RAW_NEWS_FILE = CACHE_DIR / "raw_news.json"
FILTERED_NEWS_FILE = CACHE_DIR / "filtered_news.json"
CANDIDATES_FILE = CACHE_DIR / "candidates_text.json"
FINAL_BRIEF_FILE = CACHE_DIR / "final_brief.txt"

ZHIPU_API_URL = "https://open.bigmodel.cn/api/paas/v4/chat/completions"
ZHIPU_API_KEY = os.getenv("ZHIPU_API_KEY", "")
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
QWEN_API_KEY = os.getenv("QWEN_API_KEY", "")
FEISHU_WEBHOOK = os.getenv("FEISHU_WEBHOOK", "")
FEISHU_FEEDBACK_FORM_URL = os.getenv("FEISHU_FEEDBACK_FORM_URL", "")

SOURCE_POOLS = {
    "signal_pool": [
        # 国内高频线索池
        # "https://rsshub.rssforever.com/wallstreetcn/live",
        # "https://rsshub.rssforever.com/cls/telegraph",
        # "https://hub.slarker.me/wallstreetcn/live",
        "https://hub.slarker.me/cls/telegraph",
        # 政策与规则
        "https://www.whitehouse.gov/feed/",
        
        # "https://www.miit.gov.cn/rss/rss.xml",
        # "https://www.miit.gov.cn/rss/zcwj.xml",
        # "http://www.caict.ac.cn/rss/rss.xml",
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
        # {"name": "猫目新闻", "url": "https://maomu.com/news"},
        {"name": "科创板日报AI", "url": "https://www.chinastarmarket.cn/subject/1321"},
        {"name": "财联社AI", "url": "https://www.cls.cn/subject/1321"},
        {"name": "财新科技", "url": "https://www.caixin.com/tech/"},
        {"name": "IT之家AI", "url": "https://next.ithome.com/ai"},
        # === 新增：深度科技与财经媒体 ===
        {"name": "晚点LatePost", "url": "https://www.latepost.com/"},
        
        # {"name": "36氪-未来汽车日报", "url": "https://auto.36kr.com/"},
        # {"name": "36氪-8点1氪", "url": "https://36kr.com/information/8am"},
        
        {"name": "虎嗅-24小时", "url": "https://www.huxiu.com/moment/"},
        {"name": "界面新闻-科技", "url": "https://www.jiemian.com/lists/65.html"},
        {"name": "澎湃新闻-科技", "url": "https://www.thepaper.cn/list_2567"},
        {"name": "机器之心", "url": "https://www.jiqizhixin.com/"},
        {"name": "量子位", "url": "https://www.qbitai.com/"},
        {"name": "C114 AI", "url": "https://www.c114.com.cn/ai/"},
        {"name": "虎嗅硅谷动态", "url": "https://www.huxiu.com/moment/category_feed/4.html"},
        {"name": "虎嗅大公司", "url": "https://www.huxiu.com/moment/category_feed/2.html"},
        {"name": "钛媒体快报AGI", "url": "https://www.tmtpost.com/nictation/6413309"},
    ],
    "noise_pool": [
        # "https://rsshub.rssforever.com/finance/sina/fast",
        # "https://hub.slarker.me/finance/sina/fast",
        # "https://www.qbitai.com/feed",
        # "https://www.jiqizhixin.com/feed",
        # "https://arxiv.org/rss/cs.AI",
        # "https://techcrunch.com/tag/artificial-intelligence/feed/",
    ]
}

RSS_FEEDS = SOURCE_POOLS["signal_pool"] + SOURCE_POOLS["noise_pool"]
WEB_SIGNAL_SOURCES = SOURCE_POOLS["web_signal_pool"]

IMPORTANT_ENTITIES = [
    "openai", "microsoft", "google", "alphabet", "meta", "amazon", "aws",
    "nvidia", "anthropic", "spacex", "xai", "apple", "tesla",
    "intel", "oracle", "softbank", "tsmc", "samsung",
    "英特尔", "甲骨文", "软银", "台积电", "三星",
    "阿里", "阿里云", "百度", "腾讯", "腾讯云", "华为", "华为云", "字节", "火山引擎",
    "白宫", "五角大楼", "美国商务部", "bis", "commerce department"
]

BIGTECH_CORE_ENTITIES = {
    "openai", "microsoft", "google", "alphabet", "meta", "amazon", "aws",
    "nvidia", "anthropic", "spacex", "xai", "apple", "tesla",
    "intel", "oracle", "softbank", "tsmc", "samsung",
    "英特尔", "甲骨文", "软银", "台积电", "三星",
    "阿里", "阿里云", "百度", "腾讯", "腾讯云", "华为", "华为云", "字节", "火山引擎",
    "白宫", "五角大楼", "美国商务部", "bis", "commerce department",  "欧盟委员会", "欧洲议会"

}

BROKER_KEYWORDS = [
    "研报", "券商", "中信建投", "中金公司", "华泰证券", "国泰君安",
    "招商证券", "广发证券", "申万宏源", "海通证券", "国盛证券",
    "国信证券", "东吴证券", "天风证券", "方正证券", "浙商证券",
    "民生证券", "西部证券"
]

LANE_KEYWORDS = {
    "restriction": [
        "对华", "中国", "china",
        "出口管制", "限制", "禁令", "实体清单", "审查", "制裁", "投资审查",
        "云算力限制", "美国商务部", "白宫", "行政令",
        "restriction", "export control", "sanction", "entity list",
        "screening", "ban", "curb", "executive order", "bis",
        # === 新增：更具体的地缘技术摩擦词汇 ===
        "先进制程", "光刻机", "eda", "chip 4", "四方联盟", "瓦森纳", "fdpr", "长臂管辖",
        "对华投资限制", "反向CFIUS"
    ],
    "business_action": [
        "算力合作", "加大投资",  "资金投入","资本开支", "capex",
        "成立事业群", "组织调整", "重组", "整合", "拆分",
        "成立委员会", "技术委员会", 
       "扩产", "扩建", "新建", "开建",
        "战略合作", "排他性协议", "供应链迁出", "供应链重构", "去风险", "第二供应商"
        "数据中心", "智算中心", "训练集群", "推理集群", "gpu cluster",
        "ai factory", "cluster", "data center", "infrastructure", "expansion",
        "joint venture", "partnership", "acquisition", "merger"
    ],
    "platform_rule": [
        "订阅规则", "调用限制", "接入限制", "平台规则", "使用规则",
        "商业模式", "结算规则", "分成机制", "抽佣", "平台控制权",
        "usage policy", "access policy", "platform control",
        "订阅额度", "退款通道", "第三方工具", "第三方接入",
        "反垄断", "不正当竞争", "数据隐私", "算法备案", "安全评估"
    ],
    "security": [
        "国家安全", "供应链风险", "国防部", "五角大楼", "军事用途",
        "网络攻击", "数据泄露", "关键基础设施",
        "national security", "security risk", "pentagon", "military"
    ]
}

NOISE_KEYWORDS = [
    "论文", "benchmark", "测评", "评测", "demo", "演示",
    "开源项目", "种子轮", "天使轮", "小游戏", "消费级", "arxiv",

     "模型发布", "模型升级", "小版本升级",
    "能力增强", "编程能力增强", "推理能力增强", "多模态升级",

    "价格页", "计费页", "页面内容发生变化", "pricing page", "page changed",

    "投资信心榜", "外国直接投资", "外商直接投资", "fdi",
    "榜单", "排名", "报告显示", "报告称", "吸引力",
    "v型反弹", "资产配置", "增持股票", "高收益信贷",
    "新兴市场本地利率产品", "退税额增加", "消费者提供保障",

    "谋杀未遂", "纵火未遂", "遇袭", "住宅遇袭", "嫌疑人被控", "燃烧装置",

    "票房", "哪吒", "泰坦尼克号"
]

TECH_CONTEXT_MARKERS = [
    "ai", "人工智能", "大模型", "模型", "算力", "数据中心", "智算中心",
    "gpu", "tpu", "npu", "hbm", "芯片", "半导体", "服务器",
    "云服务", "云计算", "agent", "智能体", "推理", "训练",
    "平台规则", "资本开支", "组织调整", "并购", "收购", "基础设施",
    "操作系统", "鸿蒙", "数据库", "中间件", "光通信",
    "机器人",   "元宇宙"    
]

ACTION_KEYWORDS = {
     "infra": ["数据中心", "智算中心", "训练集群", "推理集群", "gpu cluster", "data center", "cluster", "ai factory"],
    "energy": ["电力采购", "供电协议", "燃料电池电力", "power supply", "fuel cell"],
    "platform_rule": ["订阅规则", "调用限制", "第三方工具", "第三方接入", "平台规则", "usage policy", "access policy"],
    "restriction": ["出口管制", "实体清单", "禁令", "审查", "制裁", "投资审查", "executive order", "entity list", "export control"],
    "supply_chain": ["供应链", "代工", "产能", "封装", "测试", "上游", "原材料"],
    "r_and_d": ["研发中心", "实验室", "专利申请", "技术突破", "自研", "流片"],
    "ipo": ["ipo", "上市", "公开募股", "配售", "retail investors"],
    "acquisition": ["加大投资", "投资合作", "acquisition", "merger"],
    "investment": ["租赁", "数据中心租赁", "算力租用", "funding"],
    "reorg": ["成立事业群", "成立委员会", "技术委员会", "组织调整", "重组", "整合", "拆分", "架构调整"],

}

AGGREGATE_TITLE_PATTERNS = [
    "早报", "日报", "晚报", "周报", "观察", "速览", "汇总", "盘点", "合集"
]

TOKEN_WATCHLIST = []
MIN_PUBLISH_COUNT = 4
MAX_PUBLISH_COUNT = 8

MODELS = {
    "zhipu": {
        "name": "智谱GLM-4-Flash",
        "api_url": ZHIPU_API_URL,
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

# =========================
# 通用函数
# =========================
def get_article_link_for_display(article: Dict[str, Any]) -> str:
    link = str(article.get("link", "")).strip()
    if link.startswith("http://") or link.startswith("https://"):
        return link
    return "链接待核验"

def force_news_meta_block(text: str, news_date: str, news_link: str) -> str:
    """
    强制让模型输出包含：
    题目：
    日期：
    链接：
    内容：
    点评：
    """
    lines = [line.rstrip() for line in text.splitlines() if line.strip()]
    if not lines:
        return text

    new_lines = []
    has_date = any(line.startswith("日期：") for line in lines)
    has_link = any(line.startswith("链接：") for line in lines)

    for line in lines:
        if line.startswith("题目："):
            new_lines.append(line)
            if not has_date:
                new_lines.append(f"日期：{news_date}")
            if not has_link:
                new_lines.append(f"链接：{news_link}")
            continue

        if line.startswith("日期："):
            new_lines.append(f"日期：{news_date}")
            continue

        if line.startswith("链接："):
            new_lines.append(f"链接：{news_link}")
            continue

        if line.startswith("内容："):
            content = re.sub(r"^内容[：:]\s*", "", line).strip()
            content = re.sub(
                r"^\d{4}年\d{1,2}月\d{1,2}日(?:\s*\d{1,2}:\d{2})?[，,、：:\s]*",
                "",
                content
            ).strip()
            new_lines.append(f"内容：{content}")
            continue

        new_lines.append(line)

    if not any(line.startswith("日期：") for line in new_lines):
        new_lines.insert(1 if new_lines and new_lines[0].startswith("题目：") else 0, f"日期：{news_date}")

    if not any(line.startswith("链接：") for line in new_lines):
        insert_at = 2 if new_lines and new_lines[0].startswith("题目：") else 0
        new_lines.insert(insert_at, f"链接：{news_link}")

    return "\n".join(new_lines)
    
def load_style_memory() -> dict:
    path = BASE_DIR / "memory" / "style_memory.json"
    if path.exists():
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    return {
        "topic_preferences": [],
        "topic_penalties": [],
        "style_preferences": [],
        "banned_phrases": [],
        "selection_rules": [],
        "max_items": 4
    }

def log(msg: str):
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}")

def load_json(path: Path, default):
    if path.exists():
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    return default

def json_default(obj):
    if isinstance(obj, datetime):
        return obj.isoformat()
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")

def save_json(path: Path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, default=json_default)

def save_text(path: Path, text: str):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)

def safe_time_str(v):
    if isinstance(v, datetime):
        return v.isoformat()
    return str(v)

def normalize_text(article: Dict[str, Any]) -> str:
    return f"{article.get('title', '')} {article.get('summary', '')}".lower()

def contains_any(text: str, keywords: List[str]) -> bool:
    return any(str(k).lower() in text for k in keywords)

def titles_similar(t1: str, t2: str, threshold: float = 0.6) -> bool:
    t1_clean = re.sub(r"[（【】）\[\]\(\)\s]+", "", t1.lower())
    t2_clean = re.sub(r"[（【】）\[\]\(\)\s]+", "", t2.lower())
    return SequenceMatcher(None, t1_clean, t2_clean).ratio() >= threshold


# =========================
# 识别逻辑
# =========================
def detect_lane(article: Dict[str, Any]) -> str:
    text = normalize_text(article)
    for lane, kws in LANE_KEYWORDS.items():
        if contains_any(text, kws):
            return lane
    return "noise"

def detect_entity(article: Dict[str, Any]) -> str:
    text = normalize_text(article)
    for entity in IMPORTANT_ENTITIES:
        if entity.lower() in text:
            return entity
    return ""

def detect_geo(article: Dict[str, Any]) -> str:
    text = normalize_text(article)

    us_markers = [
        "u.s.", "us ", "white house", "pentagon", "bis",
        "commerce department", "美国", "白宫", "五角大楼", "美国商务部"
    ]
    china_markers = [
        "中国", "china", "阿里", "腾讯", "华为", "百度", "字节"
    ]

    if contains_any(text, us_markers):
        return "US"
    if contains_any(text, china_markers):
        return "China"
    return "Other"

def source_tier(article: Dict[str, Any]) -> str:
    url = article.get("link", "")
    source = article.get("source", "").lower()
    domain = source

    if url:
        try:
            domain = urlparse(url).netloc.lower()
        except Exception:
            pass

    official_markers = [
        "whitehouse.gov", "openai.com", "microsoft.com",
        "meta.com", "nvidia.com", "google.com", "abc.xyz", "amazon.com",
        "anthropic.com", "aliyun.com", "huawei.com", "spacex.com",
        "azure.microsoft.com", "aws.amazon.com", "cloud.google.com"
    ]
    high_signal_markers = [
        "cls.cn", "wallstreetcn.com", "caixin.com",
        "chinastarmarket.cn", "ithome.com"
    ]

    if any(x in domain for x in official_markers):
        return "official"
    if any(x in domain for x in high_signal_markers) or source in ["财联社ai", "科创板日报ai", "财新科技", "it之家ai"]:
        return "high_signal"
    return "general"

def extract_action_tag(article: Dict[str, Any]) -> str:
    text = normalize_text(article)
    for action, kws in ACTION_KEYWORDS.items():
        if contains_any(text, kws):
            return action
    return "other"

def build_event_key(article: Dict[str, Any]) -> str:
    entity = detect_entity(article)
    lane = detect_lane(article)
    action = extract_action_tag(article)

    title = article.get("title", "")
    summary = article.get("summary", "")
    text = f"{title} {summary}".lower()

    obj = ""
    object_markers = [
        "散户", "retail", "ipo", "数据中心", "data center", "燃料电池", "电力","算力",
        "技术委员会", "cto", "中国", "china", "第三方工具", "订阅"
    ]
    for marker in object_markers:
        if marker.lower() in text:
            obj = marker.lower()
            break

    return f"{entity}|{lane}|{action}|{obj}"

def is_aggregate_title(title: str) -> bool:
    if any(x in title for x in AGGREGATE_TITLE_PATTERNS):
        return True
    if "；" in title or ";" in title or "|" in title or "｜" in title:
        return True
    return False


# =========================
# 噪音识别
# =========================
def is_model_update_noise(text: str) -> bool:
    version_patterns = [
        r"\bqwen[\s\-]?\d",
        r"\bgemini[\s\-]?\d",
        r"\bgpt[\s\-]?\d",
        r"\bclaude[\s\-]?\d",
        r"\d+\.\d+(\.\d+)?",
    ]
    release_words = [
        "发布", "推出", "升级", "更新", "增强", "preview", "beta",
        "plus", "pro", "max", "turbo"
    ]
    strategy_words = [
        "租赁",  "资本开支", "数据中心", "成立新事业群",
        "重组", "整合", "限制", "禁令", "实体清单", "审查",
         "收购","加购","采购","采购算力","架构调整","算力订单","战略合作","战略提速","收紧算力","机制创新","新规则","上调算力","竞争"
    ]

    has_version = any(re.search(p, text, re.I) for p in version_patterns)
    has_release = contains_any(text, release_words)
    has_strategy = contains_any(text, strategy_words)
    return has_version and has_release and not has_strategy

def is_page_change_noise(text: str) -> bool:
    return contains_any(text, [
        "价格页", "计费页", "页面内容发生变化", "pricing page", "page changed"
    ])


# =========================
# 抓取
# =========================
def fetch_news_from_feed(feed_url: str, days: int = 2) -> List[Dict[str, Any]]:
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
            cutoff = datetime.now() - timedelta(days=days)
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
            log(f"RSS获取成功: {feed_url} -> {len(articles)} 条")
        return articles
    except Exception as e:
        log(f"RSS获取失败: {feed_url} -> {e}")
        return []

def extract_title_candidates(soup: Any, source_name: str):
    selectors_map = {
        "科创板日报AI": ["div.subject-content a", "div.news-list a", "a"],
        "财联社AI": ["div.subject-content a", "div.news-list a", "a"],
        "财新科技": ["div.content a", "div.list a", "a"],
        "IT之家AI": ["div.news-list a", "ul.list a", "a"]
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

def fetch_news_from_web_source(source: Dict[str, Any]) -> List[Dict[str, Any]]:
    if not BS4_AVAILABLE:
        log(f"跳过网页源 {source['name']}：未安装 beautifulsoup4")
        return []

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

            bad_title_patterns = [
                "登录", "注册", "首页", "更多", "下一页", "专题", "广告",
                "评论", "打开app", "查看全文", "app下载", "返回顶部"
            ]
            if any(x in title.lower() for x in bad_title_patterns):
                continue

            if re.fullmatch(r"评论\s*\(\s*\d+\s*\)", title):
                continue

            if is_aggregate_title(title):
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
            log(f"网页源获取成功: {source['name']} -> {len(dedup)} 条")
        return dedup[:30]
    except Exception as e:
        log(f"网页源抓取失败: {source['name']} -> {e}")
        return []

def fetch_page_text(url: str) -> str:
    try:
        resp = requests.get(url, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
        if resp.status_code == 200:
            text = re.sub(r"\s+", " ", resp.text)
            return text[:80000]
    except Exception as e:
        log(f"页面抓取失败 {url}: {e}")
    return ""

def enrich_article_summary(article: Dict[str, Any]) -> Dict[str, Any]:
    if article.get("summary"):
        return article

    link = article.get("link", "")
    if not link:
        return article

    text = fetch_page_text(link)
    if text:
        cleaned = re.sub(r"\s+", " ", text)
        article["summary"] = cleaned[:220]
    return article


# =========================
# 打分
# =========================
def calculate_importance_score(article: Dict[str, Any]) -> int:
    text = normalize_text(article)
    lane = detect_lane(article)
    entity = detect_entity(article)
    geo = detect_geo(article)
    tier = source_tier(article)

    score = 0
    lane_scores = {
        "restriction": 16,
        "business_action": 14,
        "platform_rule": 12,
        "security": 11,
        "noise": -20,
    }
    score += lane_scores.get(lane, -10)

    if entity:
        score += 6

    if geo == "US":
        score += 4
    elif geo == "China":
        score += 2

    strong_markers = [
       "数据中心", "智算中心",
        "训练集群", "推理集群", "成立事业群", "组织调整", "架构调整","重组", "整合",
        "出口管制", "实体清单", "禁令", "审查", "行政令", "第三方工具",
        "燃料电池电力", "供电协议", "电力采购",
        "收购","加购","采购","架构调整","算力订单","战略合作"
    ]
    weak_markers = [
        "发布", "推出", "升级", "增强", "新模型", "版本", "preview", "beta",
    ]

    if contains_any(text, strong_markers):
        score += 8
    if contains_any(text, weak_markers):
        score -= 8

    if tier == "official":
        score += 4
    elif tier == "high_signal":
        score += 2

    if is_page_change_noise(text):
        score -= 30
    if is_model_update_noise(text):
        score -= 30

    return score

def calculate_freshness_score(article: Dict[str, Any]) -> int:
    now = datetime.now()
    pub_time = article.get("time", now)
    delta = now - pub_time

    if delta <= timedelta(hours=6):
        return 3
    if delta <= timedelta(hours=24):
        return 2
    if delta <= timedelta(hours=48):
        return 1
    return 0

# =========================
# 过滤
# =========================
def hard_filter(article: Dict[str, Any]) -> tuple[bool, str]:
    lane = detect_lane(article)
    geo = detect_geo(article)
    text = normalize_text(article)
    entity = detect_entity(article)

    if not contains_any(text, TECH_CONTEXT_MARKERS):
        if not (
            entity and lane in ["restriction", "business_action", "platform_rule", "security"]
        ):
            return False, "not_ai_tech_context"

    if contains_any(text, NOISE_KEYWORDS):
        return False, "noise_keywords"

    if is_page_change_noise(text):
        return False, "page_change_noise"

    if is_model_update_noise(text):
        return False, "model_update_noise"

    article["is_broker"] = contains_any(text, BROKER_KEYWORDS)

    if article["is_broker"]:
        return False, "broker_report"

    if not entity:
        return False, "no_core_entity"

    if lane == "restriction":
        if geo != "US":
            return False, "not_us_policy"
        if not contains_any(text, ["中国", "china", "对华"]):
            return False, "not_china_related"
        return True, ""

    if lane in ["business_action", "platform_rule", "security"]:
        if entity not in BIGTECH_CORE_ENTITIES:
            return False, "entity_not_core_bigtech"

        if lane == "security":
            personal_incident_words = ["谋杀未遂", "纵火未遂", "遇袭", "住宅遇袭", "嫌疑人被控"]
            if contains_any(text, personal_incident_words):
                return False, "personal_security_incident"

        action_words = [
           "数据中心", "智算中心",
            "训练集群", "推理集群", "成立事业群", "成立委员会", "技术委员会",
            "组织调整", "高管调整",
            "裁员", "扩建", "新建", "开建",
            "订阅规则", "调用限制", "第三方工具", "第三方接入",
            "燃料电池电力", "供电协议", "电力采购"
        ]
        if not contains_any(text, action_words):
            return False, "not_real_business_action"

        return True, ""

    return False, "lane_not_allowed"

def is_recently_pushed(article: Dict[str, Any], history: List[Dict[str, Any]], days: int = 5) -> bool:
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


# =========================
# 事件归并与事件筛选
# =========================
def cluster_events(articles: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    clusters: List[Dict[str, Any]] = []

    for article in articles:
        entity = detect_entity(article)
        lane = detect_lane(article)
        action = extract_action_tag(article)

        article["entity"] = entity
        article["lane"] = lane
        article["action_tag"] = action
        article["geo"] = detect_geo(article)
        article["tier"] = source_tier(article)
        article["event_key"] = build_event_key(article)

        matched = False
        for cluster in clusters:
            same_entity = cluster["entity"] == entity
            same_lane = cluster["lane"] == lane
            same_action = cluster["action_tag"] == action
            same_key = cluster["event_key"] == article["event_key"]

            similar_title = titles_similar(
                article.get("title", ""),
                cluster["representative"].get("title", ""),
                threshold=0.55
            )

            if same_entity and same_lane and (same_key or same_action or similar_title):
                cluster["items"].append(article)
                cluster["sources"].add(article.get("source", ""))
                cluster["links"].add(article.get("link", ""))
                cluster["latest_time"] = max(cluster["latest_time"], article.get("time", datetime.now()))

                current_rep = cluster["representative"]
                current_score = 0
                new_score = 0

                if source_tier(current_rep) == "official":
                    current_score += 3
                elif source_tier(current_rep) == "high_signal":
                    current_score += 2

                if source_tier(article) == "official":
                    new_score += 3
                elif source_tier(article) == "high_signal":
                    new_score += 2

                if is_aggregate_title(current_rep.get("title", "")):
                    current_score -= 2
                if is_aggregate_title(article.get("title", "")):
                    new_score -= 2

                if new_score > current_score:
                    cluster["representative"] = article

                matched = True
                break

        if not matched:
            clusters.append({
                "entity": entity,
                "lane": lane,
                "action_tag": action,
                "event_key": article["event_key"],
                "items": [article],
                "sources": {article.get("source", "")},
                "links": {article.get("link", "")},
                "latest_time": article.get("time", datetime.now()),
                "representative": article
            })

    for cluster in clusters:
        cluster["sources"] = list(cluster["sources"])
        cluster["links"] = list(cluster["links"])

    return clusters

def score_event(event: Dict[str, Any]) -> int:
    rep = event["representative"]

    importance = calculate_importance_score(rep)
    freshness = calculate_freshness_score(rep)

    source_count = len(set(event.get("sources", [])))
    has_official = any(source_tier(x) == "official" for x in event["items"])
    has_high_signal = any(source_tier(x) == "high_signal" for x in event["items"])

    consensus_score = 0
    if source_count >= 2:
        consensus_score += 3
    if source_count >= 3:
        consensus_score += 3
    if source_count >= 4:
        consensus_score += 2
    if has_official:
        consensus_score += 2
    elif has_high_signal:
        consensus_score += 1

    noise_penalty = 0
    if is_aggregate_title(rep.get("title", "")):
        noise_penalty += 3

    total = importance * 10 + consensus_score * 5 + freshness - noise_penalty

    event["importance_score"] = importance
    event["freshness_score"] = freshness
    event["consensus_score"] = consensus_score
    event["source_count"] = source_count
    event["score"] = total

    return total

def filter_events(events: List[Dict[str, Any]], max_events: int):
    history = load_json(PUSHED_HISTORY_FILE, [])
    selected = []
    rejected = []

    for event in events:
        rep = event["representative"]

        passed, reason = hard_filter(rep)
        if not passed:
            event["reject_reason"] = reason
            rejected.append(event)
            continue

        if is_recently_pushed(rep, history):
            event["reject_reason"] = "recent_duplicate"
            rejected.append(event)
            continue

        score_event(event)

        if event["importance_score"] < 12:
            event["reject_reason"] = "low_importance"
            rejected.append(event)
            continue

        is_official_or_high_signal = any(
            source_tier(x) in ["official", "high_signal"] for x in event["items"]
        )

        if event["importance_score"] < 12:
            if not (event["importance_score"] >= 10 and is_official_or_high_signal):
                event["reject_reason"] = "low_importance"
                rejected.append(event)
                continue

        selected.append(event)

    selected.sort(
        key=lambda x: (
            -x["score"],
            -x["importance_score"],
            -x["consensus_score"],
            -x["freshness_score"],
            -x["latest_time"].timestamp()
        )
    )

    return selected[:max_events], rejected


# =========================
# 调试导出
# =========================
def save_debug_excel(
    path: Path,
    raw_articles: List[Dict[str, Any]],
    candidates_pool: List[Dict[str, Any]],
    selected_articles: List[Dict[str, Any]],
    rejected_articles: List[Dict[str, Any]]
):
    wb = Workbook()
    default_sheet = wb.active
    wb.remove(default_sheet)

    def normalize_row(item: Dict[str, Any], status: str = "") -> Dict[str, Any]:
        return {
            "title": item.get("title", ""),
            "link": item.get("link", ""),
            "source": item.get("source", ""),
            "time": item.get("time").isoformat() if isinstance(item.get("time"), datetime) else str(item.get("time", "")),
            "lane": item.get("lane", ""),
            "entity": item.get("entity", ""),
            "geo": item.get("geo", ""),
            "tier": item.get("tier", ""),
            "importance_score": item.get("importance_score", ""),
            "freshness_score": item.get("freshness_score", ""),
            "score": item.get("score", ""),
            "reject_reason": item.get("reject_reason", ""),
            "summary": item.get("summary", ""),
            "status": status,
        }

    def write_sheet(sheet_name: str, rows: List[Dict[str, Any]]):
        ws = wb.create_sheet(title=sheet_name)
        headers = [
            "title", "link", "source", "time", "lane", "entity", "geo", "tier",
            "importance_score", "freshness_score", "score", "reject_reason",
            "summary", "status"
        ]
        ws.append(headers)

        for row in rows:
            ws.append([row.get(h, "") for h in headers])

        ws.freeze_panes = "A2"

        for row_idx in range(2, ws.max_row + 1):
            cell = ws[f"B{row_idx}"]
            if cell.value and isinstance(cell.value, str) and cell.value.startswith("http"):
                cell.hyperlink = cell.value
                cell.style = "Hyperlink"

        for col_idx, col_name in enumerate(headers, 1):
            max_len = len(col_name)
            for row_idx in range(2, ws.max_row + 1):
                value = ws.cell(row=row_idx, column=col_idx).value
                if value is not None:
                    max_len = max(max_len, min(len(str(value)), 80))
            ws.column_dimensions[get_column_letter(col_idx)].width = max_len + 2

    write_sheet("01_raw_all", [normalize_row(x, "raw") for x in raw_articles])
    write_sheet("02_candidates_pool", [normalize_row(x, "candidate") for x in candidates_pool])
    write_sheet("03_final_selected", [normalize_row(x, "selected") for x in selected_articles])
    write_sheet("04_rejected", [normalize_row(x, "rejected") for x in rejected_articles])

    wb.save(path)


# =========================
# 模型调用
# =========================
def call_model(model_key: str, prompt: str) -> str:
    config = MODELS.get(model_key)
    if not config or not config["enabled"]:
        return ""

    headers = {
        "Authorization": f"Bearer {config['api_key']}",
        "Content-Type": "application/json"
    }
    payload = {
        "model": config["model_name"],
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.5,
        "max_tokens": 3000
    }

    try:
        resp = requests.post(config["api_url"], json=payload, headers=headers, timeout=60)
        if resp.status_code == 200:
            return resp.json()["choices"][0]["message"]["content"].strip()
        log(f"{config['name']} 调用失败: {resp.status_code} - {resp.text[:300]}")
        return ""
    except Exception as e:
        log(f"{config['name']} 异常: {e}")
        return ""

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
            result = future.result().strip()
            if result:
                results[name] = result
    return results

def pick_candidate_ids(news_list: List[Dict[str, Any]]) -> List[int]:
    if not ZHIPU_API_KEY:
        return list(range(1, min(len(news_list), 5) + 1))

    news_text = ""
    for i, news in enumerate(news_list, 1):
        news_date = get_news_date_for_display(news)
        news_link = get_article_link_for_display(news)
        
        news_text += (
            f"{i}. 标题：{news['title']}\n"
            f"   新闻日期：{news_date}\n"
            f"   原始链接：{news_link}\n"
            f"   摘要：{news['summary'][:200]}\n"
            f"   标签：lane={news.get('lane','')} geo={news.get('geo','')} entity={news.get('entity','')} "
            f"importance={news.get('importance_score',0)} freshness={news.get('freshness_score',0)}\n\n"
        )

    prompt = f"""你是科技巨头商业情报编辑。请从下面候选新闻中选择最值得写入简报的条目。
            原则：
            1. 重要性优先于时效性
            2. 只保留“科技巨头重大商业动作”和“美国对华重大政策”
            3. 不要选择模型更新、普通产品发布、价格页变化、国内AI政策
            4. 不要新增候选列表之外的任何新闻
            5. 只返回编号，按重要性排序
            6. 优先保留新闻日期明确、原始链接明确的条目；若链接待核验，应显著降低优先级

            候选新闻：
            {news_text}

            输出格式要求：
            只输出编号列表，JSON格式，例如：
            [1, 3, 5]
            """

    headers = {"Authorization": f"Bearer {ZHIPU_API_KEY}", "Content-Type": "application/json"}
    payload = {
        "model": "glm-4-flash",
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.1,
        "max_tokens": 200
    }

    try:
        resp = requests.post(ZHIPU_API_URL, json=payload, headers=headers, timeout=60)
        if resp.status_code == 200:
            content = resp.json()["choices"][0]["message"]["content"].strip()
            match = re.search(r"\[[\d,\s]+\]", content)
            if match:
                ids = json.loads(match.group(0))
                ids = [i for i in ids if isinstance(i, int) and 1 <= i <= len(news_list)]
                return ids[:MAX_PUBLISH_COUNT]
    except Exception as e:
        log(f"pick_candidate_ids 失败: {e}")

    return list(range(1, min(len(news_list), MAX_PUBLISH_COUNT) + 1))


# =========================
# 成稿
# =========================
def trim_brief_to_two_points(text: str) -> str:
    lines = text.splitlines()
    out = []
    point_count = 0
    in_item = False

    for line in lines:
        stripped = line.strip()

        if stripped.startswith("题目："):
            in_item = True
            point_count = 0
            out.append(line)
            continue

        if in_item and re.match(r"^\d+\.\s*", stripped):
            point_count += 1
            if point_count <= 2:
                out.append(line)
            continue

        out.append(line)

    return "\n".join(out)

def clean_title_for_brief(title: str) -> str:
    title = title.strip()

    # 去掉书名号式包裹
    title = re.sub(r"^[【\[]", "", title)
    title = re.sub(r"[】\]]$", "", title)

    # 去掉常见尾巴
    tail_patterns = [
        r"\s+后者股价今年已翻倍.*$",
        r"\s+股价.*$",
        r"\s+盘后.*$",
        r"\s+市值.*$"
    ]
    for p in tail_patterns:
        title = re.sub(p, "", title)

    return title.strip()

def render_one_news_item(news: Dict[str, Any]) -> str:
    style_memory = load_style_memory()
    clean_title = clean_title_for_brief(news.get("title", ""))
    news_date = get_news_date_for_display(news)
    news_link = get_article_link_for_display(news)

    topic_preferences = "；".join(style_memory.get("topic_preferences", []))
    topic_penalties = "；".join(style_memory.get("topic_penalties", []))
    style_preferences = "；".join(style_memory.get("style_preferences", []))
    banned_phrases = "；".join(style_memory.get("banned_phrases", []))
    selection_rules = "；".join(style_memory.get("selection_rules", []))

    style_guidance = f"""
领导风格偏好：
- 偏好主题：{topic_preferences}
- 需压低主题：{topic_penalties}
- 风格要求：{style_preferences}
- 禁用表达：{banned_phrases}
- 选题规则：{selection_rules}
"""

    prompt = f"""你是科技巨头商业情报编辑。请只基于下面这条新闻，生成一条简报。

{style_guidance}

严格要求：
1. 只能输出这一条，不得扩展为其他新闻。
2. 题目必须与原题目一致或仅轻微压缩，且不要带股价尾巴、盘后表现、市值反应。
3. 内容只概括已知事实，不得补充不存在的信息。
4. 点评必须且只能有2条。
5. 点评必须围绕以下角度：
   - 企业商业动作本身（组织调整、资本开支、基础设施、平台规则、并购投资）
   - 对竞争格局、成本结构、供应链控制力、经营模式的影响
6. 内容优先写清楚：谁进行了什么组织/资本/基础设施动作，涉及哪些业务单元或资源配置变化。
7. 不要泛泛评论宏观经济、社会治安、一般投资情绪，减少融资、并购事件。
8. 不要写成政策评论，除非该新闻本身就是美国对华政策。
9. 不要使用空泛表述，如：有助于提升竞争力、具有积极影响、体现了市场信心、反映了广泛关注。
10. 如果这条新闻明显是旧闻、重复话题、宏观评论、榜单/排名、社会新闻，请尽量压缩表达，不要拔高。
11. 不能出现以前/过时的题目，只能选择当天24小时内的新闻事件。
12. 必须单独输出“日期：”和“链接：”字段，不能把它们藏进内容里。
13. “链接：”字段必须原样使用给定原始链接，不得改写、缩写、替换成来源名。
14. 如果链接为空或不可用，必须输出“链接：链接待核验”，不得编造链接。

新闻：
题目：{clean_title}
新闻日期：{news_date}
原始链接：{news_link}
内容：{news.get("summary", "")}
链接：{news.get("link", "")}

输出格式必须严格如下：
题目：...
日期：{news_date}
链接：{news_link}
内容：...
点评：
1. ...
2. ...
"""
    all_outputs = multi_model_generate(prompt)
    if not all_outputs:
        return ""

    valid_outputs = {k: v for k, v in all_outputs.items() if v.strip()}
    if not valid_outputs:
        return ""
    best = max(valid_outputs.items(), key=lambda x: len(x[1]))[1]
    best = trim_brief_to_two_points(best).strip()
    best = force_news_meta_block(best, news_date, news_link)
    return best

def render_final_brief_from_selected_events(selected_events: List[Dict[str, Any]]) -> str:
    if not selected_events:
        return "今日无符合标准的重磅事件。"

    parts = []
    for event in selected_events:
        rep = event["representative"]
        rep_for_render = dict(rep)
        rep_for_render["summary"] = (
            f"{rep.get('summary', '')}\n"
            f"交叉验证信息：该事件共被 {event.get('source_count', 1)} 个来源提及；"
            f"来源包括：{', '.join(event.get('sources', []))[:120]}"
        )

        item_text = render_one_news_item(rep_for_render)
        if item_text:
            parts.append(item_text)

    if not parts:
        return "今日无符合标准的重磅事件。"

    return "\n\n".join(parts)


# =========================
# 飞书 / 历史
# =========================
def send_to_feishu(content: str) -> bool:
    if not FEISHU_WEBHOOK:
        log("未设置飞书Webhook，跳过推送")
        return False

    payload = {"msg_type": "text", "content": {"text": content}}
    try:
        resp = requests.post(FEISHU_WEBHOOK, json=payload, timeout=10)
        if resp.status_code == 200:
            return True
        log(f"飞书推送失败：{resp.status_code} - {resp.text}")
        return False
    except Exception as e:
        log(f"飞书推送失败：{e}")
        return False

def save_push_history(final_brief: str, selected_items: List[Dict[str, Any]] = None):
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


# =========================
# 主流程
# =========================
def build_output(final_brief: str) -> str:
    today_str = datetime.now().strftime("%Y年%m月%d日")

    feedback_part = ""
    if FEISHU_FEEDBACK_FORM_URL:
        feedback_part = (
            "\n\n—— 反馈入口 ——\n"
            f"请填写反馈表：{FEISHU_FEEDBACK_FORM_URL}\n"
        )

    feedback_template = (
        "\n—— 备用反馈模板 ——\n"
        "#反馈\n"
        "总分：1-5\n"
        "选题分：1-5\n"
        "重要性分：1-5\n"
        "风格分：1-5\n"
        "最满意：标题\n"
        "最不满意：标题\n"
        "意见：一句话说明\n"
    )

    log(f"FEISHU_FEEDBACK_FORM_URL exists: {bool(FEISHU_FEEDBACK_FORM_URL)}")
    log(f"FEISHU_FEEDBACK_FORM_URL value: {FEISHU_FEEDBACK_FORM_URL}")

    return (
        f"简报\n📰 AI新闻简报 · {today_str}\n"
        f"━━━━━━━━━━━━━━━━━━━━\n\n"
        f"{final_brief}\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"生成时间：{datetime.now().strftime('%H:%M:%S')}\n"
        f"🤖 智能体自动生成"
        f"{feedback_part}"
        f"{feedback_template}"
    )

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-feishu", action="store_true", help="本地调试时不推送飞书")
    parser.add_argument("--max-news", type=int, default=8, help="最多保留多少条候选")
    parser.add_argument("--days", type=int, default=2, help="抓取最近几天新闻")
    args = parser.parse_args()

    log("开始本地调试运行")

    all_news: List[Dict[str, Any]] = []

    for url in RSS_FEEDS:
        all_news.extend(fetch_news_from_feed(url, days=args.days))

    for source in WEB_SIGNAL_SOURCES:
        all_news.extend(fetch_news_from_web_source(source))

    save_json(RAW_NEWS_FILE, [{**x, "time": safe_time_str(x["time"])} for x in all_news])

    web_sources_need_enrich = {"财新科技", "财联社AI", "科创板日报AI", "IT之家AI"}

    enriched_news: List[Dict[str, Any]] = []
    for a in all_news:
        if a.get("source") in web_sources_need_enrich:
            a = enrich_article_summary(a)
        enriched_news.append(a)

    clustered_events = cluster_events(enriched_news)
    log(f"事件归并后共 {len(clustered_events)} 个事件簇")

    filtered_events, rejected_events = filter_events(clustered_events, max_events=args.max_news)
    log(f"过滤后最终入选 {len(filtered_events)} 个事件，被拒绝 {len(rejected_events)} 个事件")

    save_json(FILTERED_NEWS_FILE, {
        "selected_events": [
            {
                "title": x["representative"].get("title", ""),
                "entity": x.get("entity", ""),
                "lane": x.get("lane", ""),
                "action_tag": x.get("action_tag", ""),
                "sources": x.get("sources", []),
                "source_count": x.get("source_count", 0),
                "score": x.get("score", 0),
                "importance_score": x.get("importance_score", 0),
                "consensus_score": x.get("consensus_score", 0),
                "freshness_score": x.get("freshness_score", 0),
            }
            for x in filtered_events
        ],
        "rejected_events": [
            {
                "title": x["representative"].get("title", ""),
                "entity": x.get("entity", ""),
                "lane": x.get("lane", ""),
                "reject_reason": x.get("reject_reason", "")
            }
            for x in rejected_events
        ]
    })

    selected_events: List[Dict[str, Any]] = []
    selected_news: List[Dict[str, Any]] = []
    picked_ids: List[int] = []
    final_brief = "今日无符合标准的重磅事件。"

    event_representatives = [x["representative"] for x in filtered_events]

    if filtered_events:
        picked_ids = pick_candidate_ids(event_representatives)
        log(f"模型选中的事件编号: {picked_ids}")

        for idx in picked_ids:
            if 1 <= idx <= len(filtered_events):
                selected_events.append(filtered_events[idx - 1])

        if not selected_events:
            selected_events = filtered_events[:args.max_news]

        # 保底至少 4 条
        if len(selected_events) < 4:
            seen_event_keys = {x["event_key"] for x in selected_events}
            for event in filtered_events:
                if event["event_key"] not in seen_event_keys:
                    selected_events.append(event)
                    seen_event_keys.add(event["event_key"])
                if len(selected_events) >= min(4, len(filtered_events)):
                    break

        log(f"selected_events 条数: {len(selected_events)}")
        for i, x in enumerate(selected_events, 1):
            log(f"selected_events[{i}]: {x['representative'].get('title', '')}")

        save_json(CANDIDATES_FILE, {
            "picked_ids": picked_ids,
            "selected_events": [
                {
                    "title": x["representative"].get("title", ""),
                    "entity": x.get("entity", ""),
                    "lane": x.get("lane", ""),
                    "sources": x.get("sources", []),
                    "source_count": x.get("source_count", 0)
                }
                for x in selected_events
            ]
        })

        final_brief = render_final_brief_from_selected_events(selected_events)

        selected_news = [x["representative"] for x in selected_events]
        candidates_pool = [x["representative"] for x in filtered_events]
        rejected_articles = [x["representative"] for x in rejected_events]
    else:
        candidates_pool = []
        rejected_articles = []

    output = build_output(final_brief)
    save_text(FINAL_BRIEF_FILE, output)

    excel_path = Path(CACHE_DIR) / f"news_pool_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
    save_debug_excel(
        excel_path,
        raw_articles=all_news,
        candidates_pool=candidates_pool,
        selected_articles=selected_news,
        rejected_articles=rejected_articles
    )
    log(f"新闻池 Excel 已导出: {excel_path}")

    log(f"最终简报已写入: {FINAL_BRIEF_FILE}")
    print("\n" + "=" * 60)
    print(output)
    print("=" * 60 + "\n")

    if not args.no_feishu:
        send_to_feishu(output)
        save_push_history(final_brief, selected_news if selected_news else event_representatives[:args.max_news])

if __name__ == "__main__":
    main()
