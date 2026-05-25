#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import os
import re
import json
import argparse
from pathlib import Path
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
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

PUSHED_HISTORY_FILE = CACHE_DIR / "pushed_history.json"
RAW_NEWS_FILE = CACHE_DIR / "raw_news.json"
RAW_MONITOR_FILE = CACHE_DIR / "raw_monitor_brief.txt"
RAW_MONITOR_JSON_FILE = CACHE_DIR / "raw_monitor_items.json"
FILTERED_NEWS_FILE = CACHE_DIR / "filtered_news.json"
CANDIDATES_FILE = CACHE_DIR / "candidates_text.json"
FINAL_BRIEF_FILE = CACHE_DIR / "final_brief.txt"

ZHIPU_API_URL = "https://open.bigmodel.cn/api/paas/v4/chat/completions"
ZHIPU_API_KEY = os.getenv("ZHIPU_API_KEY", "")
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
QWEN_API_KEY = os.getenv("QWEN_API_KEY", "")
FEISHU_WEBHOOK = os.getenv("FEISHU_WEBHOOK", "")
FEISHU_FEEDBACK_FORM_URL = os.getenv("FEISHU_FEEDBACK_FORM_URL", "")

FEISHU_APP_ID = os.getenv("FEISHU_APP_ID", "")
FEISHU_APP_SECRET = os.getenv("FEISHU_APP_SECRET", "")
FEISHU_BITABLE_APP_TOKEN = os.getenv("FEISHU_BITABLE_APP_TOKEN", "")
FEISHU_BITABLE_TABLE_ID = os.getenv("FEISHU_BITABLE_TABLE_ID", "")


APP_TIMEZONE = os.getenv("APP_TIMEZONE", "Asia/Shanghai")
APP_TZ = ZoneInfo(APP_TIMEZONE)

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
        # DeepSeek 官方/半官方监测源：用于发现模型、API、价格和仓库变化
        {"name": "DeepSeek API Docs", "url": "https://api-docs.deepseek.com/"},
        {"name": "DeepSeek News", "url": "https://api-docs.deepseek.com/news"},
        {"name": "DeepSeek Pricing", "url": "https://api-docs.deepseek.com/quick_start/pricing"},
        {"name": "DeepSeek GitHub", "url": "https://github.com/deepseek-ai"},
        {"name": "DeepSeek HuggingFace", "url": "https://huggingface.co/deepseek-ai"},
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
    "nvidia", "anthropic", "deepseek", "deepseek ai", "深度求索", "幻方量化",
    "spacex", "xai", "apple", "tesla",
    "intel", "oracle", "softbank", "tsmc", "samsung",
    "英特尔", "甲骨文", "软银", "台积电", "三星",
    "阿里", "阿里云", "百度", "腾讯", "腾讯云", "华为", "华为云", "字节", "火山引擎",
    "白宫", "五角大楼", "美国商务部", "bis", "commerce department",
    "欧盟", "欧盟委员会", "欧洲议会", "european commission", "anthropic", "amd", "博通", "broadcom", "bytedance", "字节跳动"
]

BIGTECH_CORE_ENTITIES = {
    "openai", "microsoft", "google", "alphabet", "meta", "amazon", "aws",
    "nvidia", "anthropic", "deepseek", "deepseek ai", "深度求索", "幻方量化",
    "spacex", "xai", "apple", "tesla",
    "intel", "oracle", "softbank", "tsmc", "samsung",
    "英特尔", "甲骨文", "软银", "台积电", "三星",
    "阿里", "阿里云", "百度", "腾讯", "腾讯云", "华为", "华为云", "字节", "火山引擎",
    "白宫", "五角大楼", "美国商务部", "bis", "commerce department",  "欧盟委员会", "欧洲议会",
    "欧盟", "european commission", "anthropic", "amd", "博通", "broadcom", "bytedance", "字节跳动"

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
       
        "先进制程", "光刻机", "eda", "chip 4", "四方联盟", "瓦森纳", "fdpr", "长臂管辖",
        "对华投资限制", "反向CFIUS"
    ],
    "business_action": [
        "算力合作", "加大投资",  "资金投入","资本开支", "capex",
        "成立事业群", "组织调整", "重组", "整合", "拆分",
        "成立委员会", "技术委员会", 
       "扩产", "扩建", "新建", "开建",
        "战略合作", "排他性协议", "供应链迁出", "供应链重构", "去风险", "第二供应商",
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

     "模型升级", "小版本升级",
    "能力增强", "编程能力增强", "推理能力增强", "多模态升级",

    "价格页", "计费页", "页面内容发生变化", "pricing page", "page changed",

    "投资信心榜", "外国直接投资", "外商直接投资", "fdi",
    "榜单", "排名", "报告显示", "报告称", "吸引力",
    "v型反弹", "资产配置", "增持股票", "高收益信贷",
    "新兴市场本地利率产品", "退税额增加", "消费者提供保障",

    "谋杀未遂", "纵火未遂", "遇袭", "住宅遇袭", "嫌疑人被控", "燃烧装置",

    "票房", "哪吒", "泰坦尼克号"
]

# 严格剔除：本简报不监测 token / 币价 / 价格页 / 页面变化
HARD_NOISE_KEYWORDS = [
    "token价格", "token price", "代币价格", "币价", "币圈", "加密货币",
    "crypto", "cryptocurrency", "价格页", "计费页", "pricing page",
    "page changed", "页面内容发生变化", "价格调整", "降价", "涨价",
    "股价", "盘后", "市值", "财报电话会", "分析师称", "目标价",
    "榜单", "排名", "日报", "早报", "晚报", "周报", "合集", "盘点"
]

# 允许进入简报的“重大 AI 新闻”硬标准。
# 核心思路：宁缺毋滥。没有真实链接、没有日期、没有重大动作的一律不进。
MAJOR_EVENT_MARKERS = {
    "policy": [
        "行政令", "白宫", "美国商务部", "bis", "出口管制", "实体清单",
        "制裁", "禁令", "投资审查", "反垄断", "监管调查", "ai act",
        "executive order", "export control", "entity list", "antitrust",
        "competition", "regulation", "national security"
    ],
    "infra": [
        "数据中心", "智算中心", "训练集群", "推理集群", "gpu cluster",
        "ai factory", "data center", "supercomputer", "算力", "gpu",
        "h100", "h200", "b200", "gb200", "rubin", "blackwell",
        "资本开支", "capex", "电力采购", "供电协议", "核电", "电网"
    ],
    "chip_supply": [
        "ai芯片", "芯片", "gpu", "hbm", "先进封装", "台积电", "tsmc",
        "三星", "英伟达", "nvidia", "amd", "博通", "broadcom",
        "供应链", "代工", "产能", "封装", "服务器"
    ],
    "platform_model": [
        "chatgpt", "gpt-", "gpt ", "openai", "claude", "anthropic",
        "gemini", "deepmind", "sora", "copilot", "llama", "meta ai",
        "qwen", "通义", "deepseek", "kimi", "文心", "智能体", "agent",
        "api", "开发者平台", "平台", "操作系统"
    ],
    "business": [
        "收购", "并购", "acquisition", "merger", "投资", "战略合作",
        "joint venture", "partnership", "重组", "组织调整", "架构调整",
        "裁员", "成立事业群", "成立实验室", "签署协议", "订单", "采购"
    ],
}

MINOR_MODEL_NOISE = [
    "小版本", "能力增强", "编程能力增强", "推理能力增强", "多模态升级",
    "benchmark", "测评", "评测", "demo", "演示", "preview", "beta",
    "开源项目", "论文", "arxiv", "教程", "提示词", "插件"
]

CORE_AI_ENTITIES = set(BIGTECH_CORE_ENTITIES) | {
    "amd", "broadcom", "博通", "字节跳动", "bytedance",
    "deepseek", "deepseek ai", "深度求索", "幻方量化",
    "欧盟", "eu", "european commission", "英国", "uk", "cma",
    "中国工信部", "工信部", "国家发改委", "网信办"
}

RAW_MONITOR_ENTITIES = [
    "openai", "microsoft", "google", "deepmind", "meta", "amazon", "aws",
    "anthropic", "nvidia", "amd", "broadcom", "oracle", "xai",
    "deepseek", "deepseek ai", "深度求索", "幻方量化",
    "阿里", "阿里云", "百度", "腾讯", "腾讯云", "华为", "华为云", "字节", "火山引擎",
    "白宫", "美国商务部", "bis", "欧盟", "欧盟委员会"
]

RAW_MONITOR_ACTION_WORDS = [
    "发布", "推出", "上线", "开放", "宣布", "披露", "更新", "升级",
    "收购", "并购", "投资", "合作", "战略合作", "签署", "订单", "采购",
    "数据中心", "算力", "芯片", "gpu", "agent", "智能体", "api", "模型",
    "launch", "release", "released", "announce", "announces", "unveil",
    "roll out", "partnership", "acquisition", "investment", "data center",
    "gpu", "chip", "api", "model"
]

RAW_MONITOR_EXCLUDE_WORDS = [
    "股价", "盘后", "市值", "目标价", "分析师称",
    "榜单", "排名", "早报", "日报", "晚报", "周报", "合集", "盘点",
    "token价格", "币价", "加密货币", "crypto",
    "招聘", "活动预告", "直播", "教程", "课程", "广告"
]

RAW_MONITOR_MAX_ITEMS = 30
RAW_MONITOR_MAX_PER_ENTITY = 5
BRIEF_MAX_PER_ENTITY = 1

FLAGSHIP_MODEL_KEYWORDS = [
    "gpt-5", "gpt 5", "gpt-5.5", "gpt 5.5",
    "deepseek-v4", "deepseek v4", "deepseek-v4-flash", "deepseek-v4-pro",
    "claude 5", "gemini 3", "llama 5", "qwen4", "qwen 4", "通义千问4",
    "sora 2"
]

CONTENT_MARKETING_KEYWORDS = [
    "助力", "帮助", "案例", "客户案例", "应用案例", "实践",
    "天文学家", "研究人员", "环保", "可持续", "医疗", "教育",
    "scientists", "researchers", "helps", "using ai", "customer story",
    "case study", "sustainability", "astronomers"
]

HARD_ACTION_KEYWORDS = [
    "发布", "推出", "上线", "开放", "宣布", "收购", "并购", "投资",
    "战略合作", "签署协议", "订单", "采购", "数据中心", "资本开支",
    "出口管制", "禁令", "实体清单", "组织调整", "架构调整",
    "launch", "release", "unveil", "acquisition", "partnership",
    "data center", "capex", "export control", "order"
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

MIN_PUBLISH_COUNT = 0
MAX_PUBLISH_COUNT = 6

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
def now_local() -> datetime:
    return datetime.now(APP_TZ).replace(tzinfo=None)

def is_valid_brief_date(article: Dict[str, Any]) -> bool:
    """
    简报日期硬规则：
    - 必须有明确发布时间；
    - 只允许今天或昨天；
    - 不允许前两天及更早；
    - 不允许未来超过2小时，避免页面日期解析错误。
    """
    pub_time = article.get("event_time") or article.get("time")
    if not isinstance(pub_time, datetime):
        return False

    now = now_local()
    if pub_time > now + timedelta(hours=2):
        return False

    today = now.date()
    yesterday = today - timedelta(days=1)
    return pub_time.date() in {today, yesterday}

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
    print(f"[{now_local().strftime('%H:%M:%S')}] {msg}")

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


def parse_datetime_from_any(text: str):
    """从网页标题/正文片段里提取发布时间；提取不到就返回 None，避免把旧新闻伪装成今天。"""
    if not text:
        return None

    now = now_local()

    patterns = [
        r"(20\d{2})[-/.年](\d{1,2})[-/.月](\d{1,2})[日]?\s*(\d{1,2}:\d{2})?",
        r"(\d{1,2})[-/.月](\d{1,2})[日]?\s*(\d{1,2}:\d{2})?",
    ]

    for p in patterns:
        m = re.search(p, text)
        if not m:
            continue
        try:
            if len(m.groups()) == 4 and len(m.group(1)) == 4:
                y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
                hm = m.group(4) or "00:00"
            else:
                y, mo, d = now.year, int(m.group(1)), int(m.group(2))
                hm = m.group(3) or "00:00"
            hh, mm = [int(x) for x in hm.split(":")]
            dt = datetime(y, mo, d, hh, mm)
            # 避免抓到页面里很久以前的无关日期
            if datetime(2020, 1, 1) <= dt <= now + timedelta(days=1):
                return dt
        except Exception:
            continue

    return None

def extract_event_date_from_text(text: str):
    """从二手新闻正文中识别“事件发生/发布”的日期，用来防止今天媒体转载前两天旧闻。"""
    if not text:
        return None

    now = now_local()
    patterns = [
        r"(20\d{2})年(\d{1,2})月(\d{1,2})日.{0,30}(发布|推出|宣布|上线|开放|披露|表示|称|更新)",
        r"(\d{1,2})月(\d{1,2})日.{0,30}(发布|推出|宣布|上线|开放|披露|表示|称|更新)",
    ]

    for p in patterns:
        m = re.search(p, text)
        if not m:
            continue
        try:
            if len(m.groups()) == 4:
                y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
            else:
                y, mo, d = now.year, int(m.group(1)), int(m.group(2))
            dt = datetime(y, mo, d)
            if datetime(2024, 1, 1) <= dt <= now + timedelta(days=1):
                return dt
        except Exception:
            continue

    return None

def get_news_date_for_display(article: Dict[str, Any]) -> str:
    pub_time = article.get("time")
    if isinstance(pub_time, datetime):
        return pub_time.strftime("%Y-%m-%d %H:%M")
    if isinstance(pub_time, str) and pub_time and pub_time not in ["None", ""]:
        return pub_time[:16].replace("T", " ")
    return "页面未提供日期"

def has_valid_link(article: Dict[str, Any]) -> bool:
    link = str(article.get("link", "")).strip()
    return link.startswith("http://") or link.startswith("https://")

def is_recent_article(article: Dict[str, Any], days: int = 3) -> bool:
    pub_time = article.get("time")
    if not isinstance(pub_time, datetime):
        return False
    now = now_local()
    if pub_time > now + timedelta(hours=2):
        return False
    return now - pub_time <= timedelta(days=days)

def is_hard_noise(article: Dict[str, Any]) -> bool:
    text = normalize_text(article)
    title = str(article.get("title", "")).lower()

    if contains_any(text, HARD_NOISE_KEYWORDS):
        return True

    # 只过滤“token价格/币价”，不误伤 AI 推理 token、Token 出海等产业表述。
    token_price_patterns = [
        r"token.{0,8}(价格|报价|涨|跌|行情)",
        r"(价格|报价|行情).{0,8}token",
        r"(coin|crypto|币价|代币)"
    ]
    if any(re.search(p, text, re.I) for p in token_price_patterns):
        return True

    if is_page_change_noise(text):
        return True

    # 过滤纯股价和资本市场尾巴，不把“盘后涨跌”当重大新闻。
    market_tail = ["股价", "盘后", "目标价", "市值蒸发", "市值突破", "大涨", "大跌"]
    if contains_any(title, market_tail) and not contains_any(text, ["收购", "并购", "订单", "资本开支", "数据中心", "出口管制"]):
        return True

    return False

def is_major_model_platform_event(article: Dict[str, Any]) -> bool:
    text = normalize_text(article)
    entity = detect_entity(article)
    tier = source_tier(article)

    if not contains_any(text, MAJOR_EVENT_MARKERS["platform_model"]):
        return False

    is_flagship = contains_any(text, FLAGSHIP_MODEL_KEYWORDS)

    if contains_any(text, MINOR_MODEL_NOISE) and not is_flagship:
        # 官方源发布的旗舰模型可放行；普通媒体测评/小版本不放行。
        if tier != "official":
            return False

    release_or_rule = [
        "发布", "推出", "上线", "开放", "接入", "集成", "升级为", "全面开放",
        "launch", "launches", "launched", "release", "released", "unveil", "roll out",
        "api", "订阅", "平台规则", "开发者", "enterprise", "agent", "智能体"
    ]
    has_release = contains_any(text, release_or_rule)

    return has_release and (
        is_flagship
        or entity in CORE_AI_ENTITIES
        or tier in ["official", "high_signal"]
    )

def detect_major_event_type(article: Dict[str, Any]) -> str:
    text = normalize_text(article)

    if contains_any(text, MAJOR_EVENT_MARKERS["policy"]):
        return "policy"
    if contains_any(text, MAJOR_EVENT_MARKERS["infra"]):
        return "infra"
    if contains_any(text, MAJOR_EVENT_MARKERS["chip_supply"]):
        return "chip_supply"
    if contains_any(text, MAJOR_EVENT_MARKERS["business"]):
        return "business"
    if is_major_model_platform_event(article):
        return "model_platform"
    return "noise"



# =========================
# 识别逻辑
# =========================
def detect_lane(article: Dict[str, Any]) -> str:
    # 先按“重大事件类型”判定，避免所有模型/平台新闻都被打成 noise。
    major_type = detect_major_event_type(article)
    if major_type != "noise":
        return major_type

    text = normalize_text(article)
    for lane, kws in LANE_KEYWORDS.items():
        if contains_any(text, kws):
            return lane
    return "noise"

def detect_entity(article: Dict[str, Any]) -> str:
    text = normalize_text(article)
    # 优先长词，避免 “ai/meta”等短词误命中
    for entity in sorted(IMPORTANT_ENTITIES, key=len, reverse=True):
        e = entity.lower()
        if not e:
            continue
        if re.search(rf"(?<![a-z0-9]){re.escape(e)}(?![a-z0-9])", text, re.I) or e in text:
            return entity
    return ""

def detect_geo(article: Dict[str, Any]) -> str:
    text = normalize_text(article)

    us_markers = [
        "u.s.", "us ", "united states", "white house", "pentagon", "bis",
        "commerce department", "美国", "白宫", "五角大楼", "美国商务部"
    ]
    eu_markers = ["欧盟", "欧洲议会", "欧盟委员会", "eu ", "european commission", "brussels"]
    china_markers = [
        "中国", "china", "阿里", "腾讯", "华为", "百度", "字节", "工信部", "网信办"
    ]

    if contains_any(text, us_markers):
        return "US"
    if contains_any(text, eu_markers):
        return "EU"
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
        "whitehouse.gov", "commerce.gov", "bis.gov", "ftc.gov", "justice.gov",
        "openai.com", "microsoft.com", "meta.com", "nvidia.com", "google.com",
        "deepmind.google", "abc.xyz", "amazon.com", "anthropic.com",
        "aliyun.com", "huawei.com", "spacex.com", "tesla.com",
        "azure.microsoft.com", "aws.amazon.com", "cloud.google.com",
        "deepseek.com", "api-docs.deepseek.com", "github.com/deepseek-ai",
        "huggingface.co/deepseek-ai",
        "ec.europa.eu", "commission.europa.eu"
    ]
    high_signal_markers = [
        "cls.cn", "wallstreetcn.com", "caixin.com", "chinastarmarket.cn",
        "ithome.com", "latepost.com", "jiqizhixin.com", "qbitai.com",
        "thepaper.cn", "jiemian.com", "huxiu.com", "c114.com.cn"
    ]

    if any(x in domain for x in official_markers):
        return "official"
    if any(x in domain for x in high_signal_markers) or source in [
        "财联社ai", "科创板日报ai", "财新科技", "it之家ai", "晚点latepost",
        "机器之心", "量子位", "澎湃新闻-科技", "界面新闻-科技"
    ]:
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

        for entry in feed.entries[:40]:
            pub_time = entry.get("published_parsed") or entry.get("updated_parsed")
            if not pub_time:
                continue

            pub_date = datetime(*pub_time[:6])
            cutoff = now_local() - timedelta(days=days)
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
                "date_source": "rss",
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

        source_domain = urlparse(source["url"]).netloc.lower()

        for title, href in raw_candidates:
            title = re.sub(r"\s+", " ", title).strip()
            if len(title) < 8:
                continue

            if href.startswith("javascript:") or href.startswith("#"):
                continue

            full_url = urljoin(source["url"], href)
            article_domain = urlparse(full_url).netloc.lower()

            bad_title_patterns = [
                "登录", "注册", "首页", "更多", "下一页", "专题", "广告",
                "评论", "打开app", "查看全文", "app下载", "返回顶部",
                "联系我们", "关于我们", "隐私政策"
            ]
            if any(x in title.lower() for x in bad_title_patterns):
                continue

            if re.fullmatch(r"评论\s*\(\s*\d+\s*\)", title):
                continue

            if is_aggregate_title(title):
                continue

            # 防止抓到站外广告、频道页、列表页。
            if article_domain and source_domain not in article_domain:
                if source_domain.split(":")[0] not in article_domain:
                    continue

            # 先从标题或 URL 中试探日期；提取不到不要伪造为 today。
            guessed_time = parse_datetime_from_any(title + " " + full_url)

            articles.append({
                "title": title,
                "summary": "",
                "link": full_url,
                "source": source["name"],
                "time": guessed_time,
                "date_source": "title_or_url" if guessed_time else "unknown",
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
    link = article.get("link", "")
    if not link:
        return article

    # RSS 已有摘要时不强制抓全文，但如果没有日期，仍尝试从页面补日期。
    need_fetch = (not article.get("summary")) or not isinstance(article.get("time"), datetime)
    if not need_fetch:
        return article

    text = fetch_page_text(link)
    if text:
        cleaned = re.sub(r"\s+", " ", text)
        if not article.get("summary"):
            article["summary"] = cleaned[:300]

        event_dt = extract_event_date_from_text(f"{article.get('title', '')} {cleaned[:8000]}")
        if event_dt:
            article["event_time"] = event_dt
            article["event_date_source"] = "page_text"

        if not isinstance(article.get("time"), datetime):
            dt = parse_datetime_from_any(cleaned[:5000])
            if dt:
                article["time"] = dt
                article["date_source"] = "page"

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
        "policy": 30,
        "restriction": 32,
        "infra": 30,
        "chip_supply": 28,
        "business": 24,
        "business_action": 24,
        "platform_rule": 22,
        "model_platform": 22,
        "security": 20,
        "noise": -40,
    }
    score += lane_scores.get(lane, -20)

    if entity in CORE_AI_ENTITIES:
        score += 8
    elif entity:
        score += 4

    if geo == "US":
        score += 4
    elif geo == "EU":
        score += 3
    elif geo == "China":
        score += 2

    if tier == "official":
        score += 8
    elif tier == "high_signal":
        score += 4
    else:
        score -= 4

    strong_markers = []
    for xs in MAJOR_EVENT_MARKERS.values():
        strong_markers.extend(xs)

    if contains_any(text, strong_markers):
        score += 8

    # 旗舰模型/平台可以进，但普通模型更新必须降权。
    if contains_any(text, MINOR_MODEL_NOISE) and tier != "official":
        score -= 18

    if is_hard_noise(article):
        score -= 60
    if not has_valid_link(article):
        score -= 40
    if not is_recent_article(article, days=3):
        score -= 12

    return score

def calculate_freshness_score(article: Dict[str, Any]) -> int:
    now = now_local()
    pub_time = article.get("event_time") or article.get("time")
    if not isinstance(pub_time, datetime):
        return 0

    delta = now - pub_time

    if delta <= timedelta(hours=6):
        return 6
    if delta <= timedelta(hours=24):
        return 4
    if delta <= timedelta(hours=48):
        return 2
    if delta <= timedelta(hours=72):
        return 1
    return 0

# =========================
# 过滤
# =========================
def is_content_marketing_case(article: Dict[str, Any]) -> bool:
    text = normalize_text(article)
    domain = urlparse(article.get("link", "")).netloc.lower()
    source = article.get("source", "").lower()

    is_nvidia_blog = "blogs.nvidia.com" in domain or "nvidia" in source
    if is_nvidia_blog and contains_any(text, CONTENT_MARKETING_KEYWORDS):
        if not contains_any(text, HARD_ACTION_KEYWORDS):
            return True

    return False

def has_valid_event_date(article: Dict[str, Any]) -> bool:
    return is_valid_brief_date(article)

def hard_filter(article: Dict[str, Any]) -> tuple[bool, str]:
    lane = detect_lane(article)
    text = normalize_text(article)
    entity = detect_entity(article)
    tier = source_tier(article)

    if not has_valid_link(article):
        return False, "invalid_link"

    if is_aggregate_title(article.get("title", "")):
        return False, "aggregate_title"

    if is_hard_noise(article):
        return False, "hard_noise_token_price_or_market"

    if is_content_marketing_case(article):
        return False, "official_content_marketing_case"

    if contains_any(text, NOISE_KEYWORDS):
        # “模型发布”原来在 NOISE_KEYWORDS 里，会误杀旗舰模型；这里二次放行重大平台事件。
        if not is_major_model_platform_event(article):
            return False, "noise_keywords"

    article["is_broker"] = contains_any(text, BROKER_KEYWORDS)
    if article["is_broker"]:
        return False, "broker_report"

    if not contains_any(text, TECH_CONTEXT_MARKERS + ["chatgpt", "claude", "gemini", "sora", "copilot", "deepseek"]):
        return False, "not_ai_tech_context"

    if not entity and tier not in ["official", "high_signal"]:
        return False, "no_core_entity_or_reliable_source"

    if not has_valid_event_date(article):
        return False, "event_date_old_or_unverified"

    allowed_lanes = {
        "policy", "restriction", "infra", "chip_supply", "business",
        "business_action", "platform_rule", "model_platform", "security"
    }
    if lane not in allowed_lanes:
        return False, "lane_not_major_ai_news"

    # 企业动作必须有真实动作词，不能只是观点、预测、榜单。
    if lane in ["business", "business_action", "infra", "chip_supply", "platform_rule", "security"]:
        action_words = []
        for xs in MAJOR_EVENT_MARKERS.values():
            action_words.extend(xs)
        if not contains_any(text, action_words):
            return False, "not_real_action"

    # 模型平台事件只放行核心玩家/官方/高信号源，避免普通小模型更新。
    if lane == "model_platform" and not is_major_model_platform_event(article):
        return False, "minor_model_update"

    return True, ""

def is_recently_pushed(article: Dict[str, Any], history: List[Dict[str, Any]], days: int = 5) -> bool:
    now = now_local()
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
                cluster["latest_time"] = max(cluster["latest_time"] if isinstance(cluster["latest_time"], datetime) else datetime.min, article.get("time") if isinstance(article.get("time"), datetime) else datetime.min)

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
                "latest_time": article.get("time") if isinstance(article.get("time"), datetime) else datetime.min,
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
        consensus_score += 3
    elif has_high_signal:
        consensus_score += 1

    noise_penalty = 0
    if is_aggregate_title(rep.get("title", "")):
        noise_penalty += 6
    if is_hard_noise(rep):
        noise_penalty += 20

    total = importance * 10 + consensus_score * 5 + freshness - noise_penalty

    event["importance_score"] = importance
    event["freshness_score"] = freshness
    event["consensus_score"] = consensus_score
    event["source_count"] = source_count
    event["score"] = total

    # 写回代表新闻，供模型挑选和 Excel 调试使用。
    rep["importance_score"] = importance
    rep["freshness_score"] = freshness
    rep["score"] = total

    return total

def diversify_selected_events(events: List[Dict[str, Any]], max_events: int):
    final = []
    entity_count = {}

    for event in events:
        entity = event.get("entity") or event["representative"].get("entity") or "unknown"

        if entity != "unknown" and entity_count.get(entity, 0) >= BRIEF_MAX_PER_ENTITY:
            event["reject_reason"] = "entity_daily_cap"
            continue

        final.append(event)
        entity_count[entity] = entity_count.get(entity, 0) + 1

        if len(final) >= max_events:
            break

    return final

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

        # 宁缺毋滥：低于重大新闻阈值就不凑数。
        if event["importance_score"] < 28:
            event["reject_reason"] = "below_major_threshold"
            rejected.append(event)
            continue

        selected.append(event)

    selected.sort(
        key=lambda x: (
            -x["score"],
            -x["importance_score"],
            -x["consensus_score"],
            -x["freshness_score"],
            -x["latest_time"].timestamp() if isinstance(x.get("latest_time"), datetime) else 0
        )
    )

    selected = diversify_selected_events(selected, max_events)

    return selected, rejected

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
    # 模型不可用时，不再机械选择前 4/8 条，只选择已经过硬阈值的候选。
    fallback_ids = [
        i for i, news in enumerate(news_list, 1)
        if news.get("importance_score", calculate_importance_score(news)) >= 28
    ][:MAX_PUBLISH_COUNT]

    if not ZHIPU_API_KEY:
        return fallback_ids

    news_text = ""
    for i, news in enumerate(news_list, 1):
        news_date = get_news_date_for_display(news)
        news_link = get_article_link_for_display(news)

        news_text += (
            f"{i}. 标题：{news['title']}\n"
            f"   新闻日期：{news_date}\n"
            f"   原始链接：{news_link}\n"
            f"   摘要：{news.get('summary','')[:240]}\n"
            f"   标签：lane={news.get('lane','')} geo={news.get('geo','')} entity={news.get('entity','')} "
            f"importance={news.get('importance_score',0)} freshness={news.get('freshness_score',0)} tier={news.get('tier','')}\n\n"
        )

    prompt = f"""你是AI重大新闻简报编辑。请从下面候选新闻中选择真正值得写入简报的条目。

硬性标准：
1. 只选 AI 相关重大新闻：重大政策监管、巨头算力/芯片/数据中心/资本开支、核心模型或平台重大更新、并购/战略合作/组织调整。
2. 不要 token 价格、币价、价格页变化、页面变化、股价市值、券商研报、榜单、普通测评、小版本模型更新。
3. 宁缺毋滥：如果没有重磅新闻，可以返回 []，不要为了凑数量选择普通新闻。
4. 必须来自候选列表，不得新增新闻。
5. 优先选择日期明确、原始链接明确、来源可靠的条目。
6. 最多选择 {MAX_PUBLISH_COUNT} 条，按重要性排序。

候选新闻：
{news_text}

只输出 JSON 编号数组，例如：
[1, 3]
如果没有合格项，输出：
[]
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
            match = re.search(r"\[[\d,\s]*\]", content)
            if match:
                ids = json.loads(match.group(0))
                ids = [i for i in ids if isinstance(i, int) and 1 <= i <= len(news_list)]
                return ids[:MAX_PUBLISH_COUNT]
    except Exception as e:
        log(f"pick_candidate_ids 失败: {e}")

    return fallback_ids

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
- 禁用表达：{banned_phrases}
- 选题规则：{selection_rules}
点评必须用尖锐、有观点的语言，每条不超过2句。禁止使用"有助于""有利于""具有重要意义""体现了"等套话。
每条点评必须从以下框架中至少选择一个切入角度，并明确标注角度类型：

角度一【商业意图】：这家公司到底想干什么？是防御性动作还是进攻性动作？它想解决什么具体瓶颈？
角度二【利益链条】：谁得利、谁受损？上游供应商、下游客户、竞争对手、监管机构分别会怎么反应？
角度三【竞争位势】：这个动作是拉开差距还是缩小差距？是建立壁垒还是打破壁垒？它改变了谁的市场地位？
角度四【历史脉络】：这个动作放在近3个月的公司/行业动态里，是孤立事件还是系列动作的一环？预示着什么趋势？
角度五【反常识点】：新闻里有没有被忽视但很重要的细节？有没有和大众认知相悖的信息点？

风格要求补充：{style_preferences}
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
11. 不能出现以前/过时的题目，只能选择近72小时内且日期明确的新闻事件。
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


def is_raw_monitor_item(article: Dict[str, Any]) -> bool:
    text = normalize_text(article)
    title = article.get("title", "")
    entity = detect_entity(article)

    if not has_valid_link(article):
        return False

    if is_aggregate_title(title):
        return False

    if contains_any(text, RAW_MONITOR_EXCLUDE_WORDS):
        return False

    # 原始监测层只看今天/昨天，避免前两天旧闻混入。
    if not is_valid_brief_date(article):
        return False

    # 必须是重点主体；如果 detect_entity 未识别，则用文本包含兜底。
    if entity not in RAW_MONITOR_ENTITIES and not contains_any(text, RAW_MONITOR_ENTITIES):
        return False

    # 必须有动作词，避免纯科普、案例、宣传稿刷屏。
    if not contains_any(text, RAW_MONITOR_ACTION_WORDS):
        return False

    return True


def build_raw_monitor_items(articles: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    items = []

    for a in articles:
        if not is_raw_monitor_item(a):
            continue

        a["entity"] = detect_entity(a) or "其他"
        a["lane"] = detect_lane(a)
        a["action_tag"] = extract_action_tag(a)
        a["tier"] = source_tier(a)
        items.append(a)

    def sort_key(x):
        tier = x.get("tier", "")
        tier_score = 2 if tier == "official" else 1 if tier == "high_signal" else 0
        t = x.get("event_time") or x.get("time")
        ts = t.timestamp() if isinstance(t, datetime) else 0
        return (-tier_score, -ts)

    items.sort(key=sort_key)

    final = []
    entity_count = {}

    for item in items:
        entity = item.get("entity") or "其他"

        if entity_count.get(entity, 0) >= RAW_MONITOR_MAX_PER_ENTITY:
            continue

        final.append(item)
        entity_count[entity] = entity_count.get(entity, 0) + 1

        if len(final) >= RAW_MONITOR_MAX_ITEMS:
            break

    return final


def render_raw_monitor_brief(raw_items: List[Dict[str, Any]]) -> str:
    today_str = now_local().strftime("%Y年%m月%d日")

    if not raw_items:
        return (
            f"🛰 巨头AI原始动态监测 · {today_str}\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"今日暂无符合条件的巨头AI原始动态。"
        )

    grouped = {}
    for item in raw_items:
        entity = item.get("entity") or "其他"
        grouped.setdefault(entity, []).append(item)

    lines = [
        f"🛰 巨头AI原始动态监测 · {today_str}",
        "━━━━━━━━━━━━━━━━━━━━",
        "说明：以下为官方源/高信号源原始抓取结果，仅做监测，不代表已进入重磅简报。",
        ""
    ]

    for entity, items in grouped.items():
        lines.append(f"【{entity}】")
        for idx, item in enumerate(items, 1):
            news_date = get_news_date_for_display(item)
            title = clean_title_for_brief(item.get("title", ""))
            source = item.get("source", "")
            link = get_article_link_for_display(item)
            event_date = item.get("event_time")
            event_date_text = ""
            if isinstance(event_date, datetime) and item.get("event_date_source"):
                event_date_text = f"事件日期：{event_date.strftime('%Y-%m-%d')}｜"

            lines.append(f"{idx}. {news_date}｜{title}")
            lines.append(f"{event_date_text}来源：{source}")
            lines.append(f"链接：{link}")
            lines.append("")

    lines.append(f"生成时间：{now_local().strftime('%H:%M:%S')}")
    lines.append("🤖 原始信源自动监测")

    return "\n".join(lines).strip()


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
def get_feishu_tenant_token() -> str:
    if not FEISHU_APP_ID or not FEISHU_APP_SECRET:
        log("未配置 FEISHU_APP_ID / FEISHU_APP_SECRET，跳过飞书表格写入")
        return ""

    url = "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal"
    payload = {
        "app_id": FEISHU_APP_ID,
        "app_secret": FEISHU_APP_SECRET
    }

    try:
        resp = requests.post(url, json=payload, timeout=10)
        data = resp.json()
        if data.get("code") == 0:
            return data.get("tenant_access_token", "")
        log(f"获取 tenant_access_token 失败: {data}")
        return ""
    except Exception as e:
        log(f"获取 tenant_access_token 异常: {e}")
        return ""


def make_news_unique_id(item: Dict[str, Any]) -> str:
    raw = f"{item.get('title', '')}|{item.get('link', '')}"
    return re.sub(r"[^a-f0-9]", "", __import__("hashlib").md5(raw.encode("utf-8")).hexdigest())


def normalize_news_record_for_bitable(item: Dict[str, Any], status: str) -> Dict[str, Any]:
    pub_time = item.get("event_time") or item.get("time")
    if isinstance(pub_time, datetime):
        news_date = pub_time.strftime("%Y-%m-%d %H:%M")
    else:
        news_date = str(pub_time or "")

    return {
        "采集日期": now_local().strftime("%Y-%m-%d"),
        "新闻日期": news_date,
        "标题": item.get("title", ""),
        "链接": get_article_link_for_display(item),
        "来源": item.get("source", ""),
        "主体": item.get("entity", detect_entity(item)),
        "地区": item.get("geo", detect_geo(item)),
        "赛道": item.get("lane", detect_lane(item)),
        "动作标签": item.get("action_tag", extract_action_tag(item)),
        "重要性分": item.get("importance_score", 0),
        "时效性分": item.get("freshness_score", 0),
        "总分": item.get("score", 0),
        "状态": status,
        "拒绝原因": item.get("reject_reason", ""),
        "摘要": str(item.get("summary", ""))[:1000],
        "唯一ID": make_news_unique_id(item),
    }


def write_records_to_feishu_bitable(records: List[Dict[str, Any]]):
    log(f"准备写入飞书表格 records={len(records)}")
    log(f"FEISHU_APP_ID exists: {bool(FEISHU_APP_ID)}")
    log(f"FEISHU_APP_SECRET exists: {bool(FEISHU_APP_SECRET)}")
    log(f"FEISHU_BITABLE_APP_TOKEN exists: {bool(FEISHU_BITABLE_APP_TOKEN)}")
    log(f"FEISHU_BITABLE_TABLE_ID exists: {bool(FEISHU_BITABLE_TABLE_ID)}")
    
    if not records:
        log("无记录需要写入飞书表格")
        return

    if not FEISHU_BITABLE_APP_TOKEN or not FEISHU_BITABLE_TABLE_ID:
        log("未配置 FEISHU_BITABLE_APP_TOKEN / FEISHU_BITABLE_TABLE_ID，跳过飞书表格写入")
        return

    token = get_feishu_tenant_token()
    if not token:
        return

    url = (
        f"https://open.feishu.cn/open-apis/bitable/v1/apps/"
        f"{FEISHU_BITABLE_APP_TOKEN}/tables/{FEISHU_BITABLE_TABLE_ID}/records/batch_create"
    )

    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json"
    }

    # 飞书批量新增记录有单次条数上限；这里每批 100 条，比较稳。
    batch_size = 100
    success_count = 0

    for i in range(0, len(records), batch_size):
        batch = records[i:i + batch_size]
        payload = {
            "records": [
                {"fields": r}
                for r in batch
            ]
        }

        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=20)
            data = resp.json()
            if data.get("code") == 0:
                success_count += len(batch)
            else:
                log(f"飞书表格写入失败: {data}")
        except Exception as e:
            log(f"飞书表格写入异常: {e}")

    log(f"飞书表格写入完成：{success_count}/{len(records)} 条")

def write_news_monitor_to_bitable(
    raw_monitor_items: List[Dict[str, Any]],
    selected_news: List[Dict[str, Any]],
    candidates_pool: List[Dict[str, Any]],
    rejected_articles: List[Dict[str, Any]]
):
    records = []

    # 1. 原始动态监测：你最想长期追踪的池子
    for item in raw_monitor_items:
        records.append(normalize_news_record_for_bitable(item, "原始动态监测"))

    # 2. 最终入选：真正进入简报
    selected_links = {x.get("link", "") for x in selected_news}
    for item in selected_news:
        records.append(normalize_news_record_for_bitable(item, "最终入选"))

    # 3. 候选池：通过硬筛但没最终入选
    for item in candidates_pool:
        if item.get("link", "") not in selected_links:
            records.append(normalize_news_record_for_bitable(item, "候选未入选"))

    # 4. 被拒绝：可用于复盘规则
    for item in rejected_articles:
        records.append(normalize_news_record_for_bitable(item, "已过滤"))

    # 简单去重，防止同一条以 raw/candidate 重复写太多
    seen = set()
    deduped = []
    for r in records:
        key = r.get("唯一ID")
        status = r.get("状态")
        # 同一新闻允许在“原始动态监测/最终入选”出现一次，但同状态不重复
        pair_key = f"{key}|{status}"
        if pair_key in seen:
            continue
        seen.add(pair_key)
        deduped.append(r)

    write_records_to_feishu_bitable(deduped)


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
    now_str = now_local().isoformat()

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
    now = now_local()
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
    today_str = now_local().strftime("%Y年%m月%d日")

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
        f"生成时间：{now_local().strftime('%H:%M:%S')}\n"
        f"🤖 智能体自动生成"
        f"{feedback_part}"
        f"{feedback_template}"
    )

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-feishu", action="store_true", help="本地调试时不推送飞书")
    parser.add_argument("--max-news", type=int, default=8, help="最多保留多少条候选")
    parser.add_argument("--days", type=int, default=2, help="抓取最近几天新闻")
    parser.add_argument(
        "--mode",
        choices=["raw_monitor", "brief", "both"],
        default="both",
        help="运行模式：raw_monitor=只推原始巨头动态；brief=只推AI简报；both=两者都推"
    )
    args = parser.parse_args()

    log(f"开始运行，mode={args.mode}")

    all_news: List[Dict[str, Any]] = []

    for url in RSS_FEEDS:
        all_news.extend(fetch_news_from_feed(url, days=args.days))

    for source in WEB_SIGNAL_SOURCES:
        all_news.extend(fetch_news_from_web_source(source))

    save_json(RAW_NEWS_FILE, [{**x, "time": safe_time_str(x.get("time"))} for x in all_news])

    # 所有网页源都需要补摘要/日期；否则旧闻会被误标成今天，链接也难核验。
    enriched_news: List[Dict[str, Any]] = []
    for a in all_news:
        if a.get("date_source") == "unknown" or not a.get("summary"):
            a = enrich_article_summary(a)
        enriched_news.append(a)

    # 第一条消息：巨头AI原始动态监测。不调用模型，不写点评。
    raw_monitor_items = build_raw_monitor_items(enriched_news)
    raw_monitor_output = render_raw_monitor_brief(raw_monitor_items)
    save_json(
        RAW_MONITOR_JSON_FILE,
        [{**x, "time": safe_time_str(x.get("time")), "event_time": safe_time_str(x.get("event_time"))} for x in raw_monitor_items]
    )
    save_text(RAW_MONITOR_FILE, raw_monitor_output)

    if args.mode == "raw_monitor":
        write_news_monitor_to_bitable(
            raw_monitor_items=raw_monitor_items,
            selected_news=[],
            candidates_pool=[],
            rejected_articles=[]
        )
        print("\n" + "=" * 60)
        print(raw_monitor_output)
        print("=" * 60 + "\n")

        if not args.no_feishu:
            send_to_feishu(raw_monitor_output)

        return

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

    brief_output = build_output(final_brief)
    save_text(FINAL_BRIEF_FILE, brief_output)

    excel_path = Path(CACHE_DIR) / f"news_pool_{now_local().strftime('%Y%m%d_%H%M%S')}.xlsx"
    save_debug_excel(
        excel_path,
        raw_articles=all_news,
        candidates_pool=candidates_pool,
        selected_articles=selected_news,
        rejected_articles=rejected_articles
    )
    log(f"新闻池 Excel 已导出: {excel_path}")

    write_news_monitor_to_bitable(
    raw_monitor_items=raw_monitor_items,
    selected_news=selected_news,
    candidates_pool=candidates_pool,
    rejected_articles=rejected_articles
    )

    if args.mode == "both":
        print("\n" + "=" * 60)
        print(raw_monitor_output)
        print("=" * 60 + "\n")

    print("\n" + "=" * 60)
    print(brief_output)
    print("=" * 60 + "\n")

    if not args.no_feishu:
        if args.mode == "both":
            send_to_feishu(raw_monitor_output)

        send_to_feishu(brief_output)
        save_push_history(
            final_brief,
            selected_news if selected_news else event_representatives[:args.max_news]
        )

if __name__ == "__main__":
    main()
