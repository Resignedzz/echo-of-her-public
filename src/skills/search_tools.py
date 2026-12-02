"""
搜索工具集 — Search Tools
为研究员技能提供信息检索能力

搜索源（按优先级）：
1. 本地知识库 RAG（内置主题，离线可用）
2. 维基百科 API（需要网络）
3. DuckDuckGo（需要网络，备用）
"""
from __future__ import annotations

import asyncio
import copy
import html as _html
import json
import logging
import os
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from dataclasses import dataclass, field
from typing import Optional

import aiohttp

log = logging.getLogger(__name__)

# 搜索结果缓存：同一查询 30 分钟内不再请求（SerpAPI 按次计费，避免重复烧额度）
SEARCH_CACHE_TTL = 1800
SEARCH_CACHE_MAX = 128
_SEARCH_CACHE: dict[tuple, tuple[float, "SearchResponse"]] = {}


def _remember(key: tuple, resp: "SearchResponse") -> None:
    if len(_SEARCH_CACHE) >= SEARCH_CACHE_MAX:
        _SEARCH_CACHE.pop(next(iter(_SEARCH_CACHE)))
    _SEARCH_CACHE[key] = (time.time(), resp)


# ─── 时效性处理：时政/天气类查询必须用到最新页面 ─────────────

_FRESH_WORDS = ("天气", "今天", "明天", "昨天", "现在", "最新", "新闻",
                "股价", "比分", "汇率", "油价", "票价")
_DATE_FORMATS = ("%b %d, %Y", "%B %d, %Y", "%Y-%m-%d", "%Y/%m/%d",
                 "%d %b %Y", "%Y年%m月%d日", "%m/%d/%Y")


def _wants_fresh(query: str) -> bool:
    return any(w in query for w in _FRESH_WORDS)


def _is_google_redirect(link: str) -> bool:
    """SerpAPI 会把部分结果包成 google.com/goto?url=...，这种链接无法作为来源引用。"""
    parsed = urllib.parse.urlparse(link or "")
    host = parsed.netloc.lower()
    return host.endswith("google.com") and parsed.path.startswith("/goto")


def _parse_date(text) -> datetime | None:
    """尽力解析搜索结果里的发布日期；解析不了返回 None"""
    if not text:
        return None
    t = str(text).strip()[:32]
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(t, fmt)
        except ValueError:
            continue
    m = re.search(r"(\d{4})[-/年.](\d{1,2})[-/月.](\d{1,2})", t)
    if m:
        try:
            return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    return None


# ═══════════════════════════════════════════════════════
#  来源可信度：官方/政府/学术 > 主流媒体 > 博客社区 > 未知
# ═══════════════════════════════════════════════════════

_HIGH_CRED_HOSTS = (
    # 政府 / 国际组织
    ".gov", ".gov.cn", ".mil", "who.int", "un.org", "europa.eu",
    # 教育 / 科研
    ".edu", ".edu.cn", ".ac.uk", ".ac.cn",
    # 官方技术文档
    "docs.python.org", "python.org", "developer.mozilla.org",
    "w3.org", "react.dev", "nodejs.org", "developer.apple.com",
    "learn.microsoft.com", "docs.oracle.com", "kubernetes.io",
)
_MEDIA_CRED_HOSTS = (
    "xinhuanet.com", "news.cn", "people.com.cn", "cctv.com", "chinadaily.com.cn",
    "thepaper.cn", "caixin.com", "reuters.com", "apnews.com", "bbc.com",
    "bbc.co.uk", "nytimes.com", "bloomberg.com", "github.com", "stackoverflow.com",
)
_LOW_CRED_HOSTS = (
    "csdn.net", "cnblogs.com", "zhihu.com", "jianshu.com", "medium.com",
    "blogspot.com", "wordpress.com", "substack.com", "toutiao.com",
    "baijiahao.baidu.com",
)


def score_credibility(url: str) -> tuple[float, str]:
    """按域名层级给来源打分，返回 (分数, 标签)。"""
    raw = (url or "").strip().lower()
    if raw.startswith("kb://"):
        return 0.8, "高"
    host = urllib.parse.urlparse(raw).netloc.lower()
    if not host:
        return 0.5, "中"
    if "wikipedia.org" in host:
        return 0.8, "高"
    if any(h in host for h in _HIGH_CRED_HOSTS):
        return 0.9, "高"
    if any(h in host for h in _MEDIA_CRED_HOSTS):
        return 0.7, "中"
    if any(h in host for h in _LOW_CRED_HOSTS):
        return 0.35, "低"
    return 0.5, "中"


@dataclass
class SearchResult:
    """单条搜索结果"""
    title: str
    snippet: str
    url: str
    source: str = ""
    relevance: float = 1.0
    raw: dict = field(default_factory=dict)
    content: str = ""            # 网页正文（正文抽取结果，未抽取时为空）
    credibility: float = 0.5     # 来源可信度 0~1
    credibility_label: str = "中"

    def to_dict(self) -> dict:
        return {
            "title": self.title,
            "snippet": self.snippet,
            "url": self.url,
            "source": self.source,
            "relevance": round(self.relevance, 3),
            "credibility": round(self.credibility, 2),
            "credibility_label": self.credibility_label,
            "has_fulltext": bool(self.content),
        }


@dataclass
class SearchResponse:
    """搜索响应"""
    query: str
    results: list[SearchResult] = field(default_factory=list)
    total: int = 0
    source: str = ""
    error: str = ""

    def to_dict(self) -> dict:
        return {
            "query": self.query,
            "total": self.total,
            "source": self.source,
            "error": self.error,
            "results": [r.to_dict() for r in self.results],
        }


# ═══════════════════════════════════════════════════════
#  本地知识库 RAG（内置，离线可用）
# ═══════════════════════════════════════════════════════

class LocalKnowledgeBase:
    """
    本地知识库 RAG 搜索
    
    内置多个领域的知识条目，用于演示搜索能力。
    完全离线，不需要网络。
    后续可以扩展为从文件/数据库/向量库加载。
    """

    # 内置知识库（可以不断扩充）
    _KB = [
        # 人工智能
        {
            "title": "人工智能（AI）",
            "category": "计算机科学",
            "content": (
                "人工智能（Artificial Intelligence，简称AI）是研究、开发用于模拟、延伸和扩展人类智能的理论、方法、技术及应用系统的一门新的技术科学。"
                "人工智能是计算机科学的一个分支，它企图了解智能的实质，并生产出一种新的能以人类智能相似的方式做出反应的智能机器。"
                "该领域的研究包括机器人、语言识别、图像识别、自然语言处理和专家系统等。\n\n"
                "人工智能可以分为弱人工智能（Narrow AI）和强人工智能（General AI）。"
                "弱人工智能是擅长于单个方面的人工智能，比如下棋、语音识别、图像识别等。"
                "强人工智能是指在各方面都能与人类比肩的人工智能，人类能干的脑力活它都能干。\n\n"
                "人工智能的核心技术包括：机器学习、深度学习、自然语言处理、计算机视觉、知识图谱、强化学习等。"
                "近年来，随着大语言模型（LLM）的兴起，人工智能在自然语言理解、内容生成、代码编写等领域取得了突破性进展。"
            ),
            "tags": ["人工智能", "AI", "机器学习", "深度学习", "大语言模型", "计算机科学"],
        },
        {
            "title": "机器学习（Machine Learning）",
            "category": "人工智能",
            "content": (
                "机器学习是人工智能的一个核心分支，专门研究计算机怎样模拟或实现人类的学习行为，以获取新的知识或技能，重新组织已有的知识结构使之不断改善自身的性能。\n\n"
                "机器学习的基本思想是让计算机从数据中自动学习规律，而不是人工编写所有规则。"
                "它的核心是算法，通过对大量数据进行训练，让模型从中提取模式和规律。\n\n"
                "机器学习主要分为三类：\n"
                "1. 监督学习（Supervised Learning）：使用有标签的数据训练，如分类、回归。常见算法有线性回归、决策树、支持向量机、神经网络等。\n"
                "2. 无监督学习（Unsupervised Learning）：使用无标签的数据训练，如聚类、降维。常见算法有K-Means聚类、主成分分析（PCA）等。\n"
                "3. 强化学习（Reinforcement Learning）：智能体通过与环境交互获得奖励来学习策略，如AlphaGo。\n\n"
                "深度学习是机器学习的一个子领域，使用多层神经网络来学习数据的层次化表示，在图像识别、自然语言处理等领域取得了巨大成功。"
            ),
            "tags": ["机器学习", "ML", "深度学习", "神经网络", "监督学习", "无监督学习", "强化学习"],
        },
        {
            "title": "深度学习（Deep Learning）",
            "category": "机器学习",
            "content": (
                "深度学习是机器学习的一个分支，它基于人工神经网络，尤其是多层神经网络，来学习数据的层次化表示。\n\n"
                "深度学习的核心思想是：通过多层非线性变换，将原始数据逐层抽象，从低级特征到高级特征，最终实现对数据的理解和分类。\n\n"
                "常见的深度学习模型包括：\n"
                "- 卷积神经网络（CNN）：主要用于图像识别、计算机视觉领域\n"
                "- 循环神经网络（RNN/LSTM）：主要用于序列数据，如自然语言处理、语音识别\n"
                "- Transformer：基于自注意力机制的模型，是当前大语言模型的基础架构\n"
                "- 生成对抗网络（GAN）：用于生成图像、视频等内容\n\n"
                "深度学习的成功得益于三个因素：大数据、大算力、算法改进。"
                "2012年AlexNet在ImageNet竞赛中的胜利标志着深度学习时代的开始。"
            ),
            "tags": ["深度学习", "神经网络", "CNN", "RNN", "Transformer", "GPT", "计算机视觉"],
        },
        # 量子计算
        {
            "title": "量子计算（Quantum Computing）",
            "category": "计算机科学",
            "content": (
                "量子计算是一种利用量子力学原理进行信息处理的新型计算范式。"
                "与传统计算机使用经典比特（bit）不同，量子计算机使用量子比特（qubit）作为基本信息单元。\n\n"
                "量子计算的核心原理包括：\n"
                "1. 量子叠加（Superposition）：量子比特可以同时处于0和1的叠加态，而不是像经典比特那样只能是0或1。\n"
                "2. 量子纠缠（Entanglement）：两个或多个量子比特可以处于纠缠态，一个的状态会立即影响另一个，无论距离多远。\n"
                "3. 量子干涉（Interference）：利用量子态的波粒二象性，通过干涉增强正确结果的概率，抵消错误结果的概率。\n\n"
                "量子计算机在某些特定问题上具有指数级加速的潜力，例如：\n"
                "- Shor算法：大数质因数分解，对现有的RSA加密体系构成威胁\n"
                "- Grover算法：无序数据库搜索，平方级加速\n"
                "- 量子模拟：模拟量子系统，用于材料科学、药物研发\n"
                "- 优化问题：组合优化、机器学习等\n\n"
                "目前量子计算仍处于早期阶段，主要挑战包括量子比特的稳定性、纠错、可扩展性等。"
                "IBM、Google、微软等公司都在研发量子计算机，Google在2019年宣布实现了'量子优越性'。"
            ),
            "tags": ["量子计算", "量子比特", "量子叠加", "量子纠缠", "qubit", "量子优越性", "Shor算法", "Grover算法"],
        },
        # 大语言模型
        {
            "title": "大语言模型（Large Language Model, LLM）",
            "category": "人工智能",
            "content": (
                "大语言模型（Large Language Model，简称LLM）是一种基于深度学习的自然语言处理模型，"
                "它通过在大规模文本语料上进行预训练，学习语言的统计规律和知识，从而能够生成、理解和处理自然语言。\n\n"
                "大语言模型的核心架构是Transformer，特别是其中的自注意力机制（Self-Attention），"
                "它让模型能够捕捉长距离的语言依赖关系。\n\n"
                "大语言模型的特点：\n"
                "1. 规模大：参数数量从数十亿到数千亿不等\n"
                "2. 预训练+微调：先在大规模通用语料上预训练，再通过微调适应特定任务\n"
                "3. 涌现能力：当模型规模达到一定程度时，会出现一些小模型没有的能力，如思维链推理\n"
                "4. 上下文学习：可以通过少量示例（few-shot）或零样本（zero-shot）完成新任务\n\n"
                "代表性的大语言模型包括GPT系列、Claude、Gemini、Llama、Qwen、DeepSeek等。"
                "大语言模型的应用包括对话AI、内容生成、代码编写、翻译、摘要、问答等。"
            ),
            "tags": ["大语言模型", "LLM", "GPT", "Transformer", "自然语言处理", "NLP", "预训练", "微调"],
        },
        # Python 编程
        {
            "title": "Python 编程语言",
            "category": "计算机科学",
            "content": (
                "Python是一种高级、解释型、通用的编程语言，由Guido van Rossum于1991年首次发布。"
                "Python的设计哲学强调代码的可读性和简洁的语法，使用缩进来划分代码块。\n\n"
                "Python的特点：\n"
                "- 简单易学：语法简洁清晰，接近自然语言\n"
                "- 解释执行：不需要编译，直接运行\n"
                "- 跨平台：支持Windows、macOS、Linux等\n"
                "- 丰富的库：标准库和第三方库非常丰富\n"
                "- 多范式：支持面向对象、函数式、过程式编程\n\n"
                "Python的应用领域非常广泛：\n"
                "- Web开发：Django、Flask、FastAPI\n"
                "- 数据科学与机器学习：NumPy、Pandas、scikit-learn、TensorFlow、PyTorch\n"
                "- 自动化与脚本：系统管理、爬虫、测试\n"
                "- 科学计算：SciPy、Matplotlib\n"
                "- 人工智能：深度学习框架、大语言模型\n\n"
                "Python目前是最流行的编程语言之一，在TIOBE排行榜上长期位居前三。"
            ),
            "tags": ["Python", "编程语言", "编程", "代码", "人工智能", "数据科学", "机器学习"],
        },
        # 区块链
        {
            "title": "区块链（Blockchain）",
            "category": "计算机科学",
            "content": (
                "区块链是一种分布式数据库技术，通过密码学方法将数据区块按时间顺序链接起来，形成不可篡改的链式结构。\n\n"
                "区块链的核心特性：\n"
                "1. 去中心化：没有中心化的管理机构，数据由多个节点共同维护\n"
                "2. 不可篡改：一旦数据写入区块链，就很难修改，需要控制超过51%的算力才能篡改\n"
                "3. 透明可追溯：所有交易记录都是公开的，任何人都可以查询\n"
                "4. 集体维护：由网络中的所有节点共同维护数据的一致性\n\n"
                "区块链的类型：\n"
                "- 公有链：任何人都可以参与，如比特币、以太坊\n"
                "- 联盟链：由多个机构共同管理，如Hyperledger\n"
                "- 私有链：由单一机构控制，主要用于企业内部\n\n"
                "区块链的应用：\n"
                "- 加密货币：比特币、以太坊等\n"
                "- 智能合约：自动执行的合约代码\n"
                "- 供应链金融：追踪商品流向\n"
                "- 身份认证：去中心化身份系统\n"
                "- 存证与溯源：确保数据的真实性和完整性"
            ),
            "tags": ["区块链", "比特币", "以太坊", "加密货币", "智能合约", "去中心化", "分布式账本"],
        },
    ]

    @classmethod
    def search(cls, query: str, limit: int = 5) -> SearchResponse:
        """
        搜索本地知识库
        
        使用简单的关键词匹配 + TF-IDF 风格的评分
        对长query做核心主题提取，提高匹配率
        """
        resp = SearchResponse(query=query, source="本地知识库")

        if not query or not cls._KB:
            return resp

        # 提取核心搜索词（对长query做简化）
        core_keywords = cls._extract_core_keywords(query)
        query_lower = query.lower()

        scored_results = []

        for entry in cls._KB:
            title_lower = entry["title"].lower()
            content_lower = entry["content"].lower()
            tags_lower = [t.lower() for t in entry.get("tags", [])]

            score = 0.0

            # 1. 标题完全匹配（核心短语，去掉空格后比较）
            if any(
                len(kw) >= 2 and kw.replace(" ", "") in title_lower.replace(" ", "")
                for kw in core_keywords
            ):
                score += 0.35

            # 2. 整个query在标题中（子串匹配，去空格）
            if query_lower.replace(" ", "") in title_lower.replace(" ", ""):
                score += 0.2

            # 3. 标题关键词匹配（用核心词）
            title_hits = sum(
                1 for w in core_keywords
                if len(w) >= 2 and w.replace(" ", "") in title_lower.replace(" ", "")
            )
            title_bonus = title_hits / max(len([w for w in core_keywords if len(w) >= 2]), 1)
            score += 0.2 * title_bonus

            # 4. 标签匹配
            tag_hits = sum(
                1 for w in core_keywords
                if len(w) >= 2 and any(
                    w.replace(" ", "") in tag.replace(" ", "")
                    for tag in tags_lower
                )
            )
            tag_bonus = tag_hits / max(len([w for w in core_keywords if len(w) >= 2]), 1)
            score += 0.15 * tag_bonus

            # 5. 内容关键词匹配
            content_hits = sum(
                1 for w in core_keywords
                if len(w) >= 2 and w.replace(" ", "") in content_lower.replace(" ", "")
            )
            content_bonus = content_hits / max(len([w for w in core_keywords if len(w) >= 2]), 1)
            score += 0.1 * content_bonus

            # 6. 短核心词的模糊匹配（2字词，在标题/标签/内容中出现）
            short_keywords = [w for w in core_keywords if 2 <= len(w) <= 3]
            if short_keywords:
                short_hits = 0
                for w in short_keywords:
                    w_clean = w.replace(" ", "")
                    if w_clean in title_lower.replace(" ", "") or \
                       any(w_clean in t.replace(" ", "") for t in tags_lower):
                        short_hits += 1
                if short_hits > 0:
                    score += 0.1 * (short_hits / len(short_keywords))

            # 7. 核心词命中检查（至少有一个核心词命中标题/标签才计分）
            has_core_hit = any(
                len(w) >= 2 and (
                    w.replace(" ", "") in title_lower.replace(" ", "") or
                    any(w.replace(" ", "") in tag.replace(" ", "") for tag in tags_lower)
                )
                for w in core_keywords
            )
            if not has_core_hit and score < 0.2:
                continue  # 完全不相关，跳过

            if score > 0.05:
                # 提取最相关的片段作为摘要
                snippet = cls._extract_snippet(core_keywords, entry["content"])

                scored_results.append((
                    SearchResult(
                        title=entry["title"],
                        snippet=snippet,
                        url=f"kb://{entry['category']}/{entry['title']}",
                        source=entry["category"],
                        relevance=min(1.0, score),
                        raw={"category": entry["category"], "tags": entry.get("tags", [])},
                    ),
                    score,
                ))

        # 按分数排序
        scored_results.sort(key=lambda x: x[1], reverse=True)

        resp.results = [r[0] for r in scored_results[:limit]]
        resp.total = len(resp.results)

        return resp

    @staticmethod
    def _extract_core_keywords(query: str) -> list[str]:
        """
        从query中提取核心关键词
        
        策略：
        1. 先清理常见的前缀/后缀（"写一篇关于"、"介绍一下"等）
        2. 按标点、虚词、空格分割
        3. 去掉停用词
        4. 保留名词性短语和技术术语
        5. 按重要性排序（越长越重要）
        """
        import re as _re

        q = query.lower().strip()

        # 常见前缀模式（整体移除）
        prefix_patterns = [
            r'^(写一篇|写个|写份|撰写|创作|生成|介绍一下|解释一下|说明一下|分析一下|帮我|请帮我|你知道|告诉我|说说|讲讲|谈谈)\s*(关于|有关|对于)?\s*',
            r'^(什么是|什么叫|什么是|为什么|怎么|如何|怎样|哪些|多少)\s*',
            r'^(.+?)(的文章|的报告|的科普|的介绍|的总结|的详解|的分析|的研究)$',
        ]
        for pat in prefix_patterns:
            match = _re.match(pat, q)
            if match:
                # 对于第三种模式（提取中间的主题）
                if match.lastindex and match.lastindex >= 1 and pat.startswith('^(.+?)'):
                    q = match.group(1)
                else:
                    q = q[match.end():]
                break

        # 停用词（会被跳过的词）
        stop_words = {
            "什么", "为什么", "怎么", "如何", "哪些", "多少", "怎样",
            "是", "的", "了", "和", "与", "及", "或", "在", "有", "被", "让",
            "介绍", "解释", "说明", "分析", "研究", "关于", "对于", "有关",
            "基本", "原理", "技术", "应用", "发展", "现状", "前景", "方面",
            "一篇", "文章", "报告", "科普", "总结", "详解", "入门", "基础",
            "请", "帮", "我", "你", "我们", "一下", "这个", "那个",
            "写一篇", "写个", "写份", "撰写", "创作", "生成",
            "科普文章", "介绍文", "技术详解",
        }

        # 分割：按标点、常见虚词、空格
        # 用多个分隔符来切分
        parts = _re.split(
            r"[，。、；：？！,.?!;:《》“”‘’\s]+"  # 标点
            r'|的|和|与|及|或|在|有|是|被|让|把|将',  # 虚词
            q
        )
        parts = [p.strip() for p in parts if p.strip() and len(p) >= 2]

        # 对每个部分，再剥离常见后缀（得到更核心的词）
        suffixes = [
            "介绍", "简介", "概述", "详解", "分析", "研究",
            "入门", "基础", "技术", "原理", "是什么", "怎么样",
            "编程", "语言", "计算",
        ]
        expanded_parts = []
        for p in parts:
            expanded_parts.append(p)
            # 尝试剥离后缀
            for suf in suffixes:
                if p.endswith(suf) and len(p) > len(suf) + 1:
                    stripped = p[:-len(suf)]
                    if len(stripped) >= 2 and stripped not in expanded_parts:
                        expanded_parts.append(stripped)
        parts = expanded_parts

        # 过滤停用词
        keywords = [p for p in parts if p not in stop_words]

        # 如果过滤后太少，从原query中做2字以上分词补充
        if len(keywords) < 2:
            all_words = _re.findall(r'[\w\u4e00-\u9fff]{2,}', q)
            all_words = [w for w in all_words if w not in stop_words]
            keywords = list(dict.fromkeys(all_words + keywords))  # 去重保序

        # 按长度降序（长词更可能是核心概念）
        keywords.sort(key=len, reverse=True)

        return keywords[:8]  # 最多保留 8 个核心词

    @staticmethod
    def _extract_snippet(query_words: set[str], content: str, max_len: int = 400) -> str:
        """从内容中提取最相关的片段"""
        # 简单处理：取前 max_len 字，优先找包含关键词的句子
        sentences = re.split(r'[。！？.!?\n]', content)
        sentences = [s.strip() for s in sentences if s.strip()]

        if not sentences:
            return content[:max_len]

        # 找包含关键词最多的句子作为开头
        best_idx = 0
        best_score = 0
        for i, sent in enumerate(sentences):
            sent_lower = sent.lower()
            score = sum(1 for w in query_words if w in sent_lower)
            if score > best_score:
                best_score = score
                best_idx = i

        # 从最佳句子开始，向后拼接直到达到长度限制
        snippet_parts = []
        current_len = 0
        for i in range(best_idx, len(sentences)):
            sent = sentences[i]
            if current_len + len(sent) > max_len:
                # 截取一部分
                remaining = max_len - current_len
                if remaining > 20:
                    snippet_parts.append(sent[:remaining] + "...")
                break
            snippet_parts.append(sent)
            current_len += len(sent) + 1
            if current_len >= max_len:
                break

        result = "。".join(snippet_parts)
        if len(sentences) > best_idx + len(snippet_parts):
            result += "..."

        return result


# ═══════════════════════════════════════════════════════
#  维基百科搜索（需要网络）
# ═══════════════════════════════════════════════════════

class WikipediaSearch:
    """维基百科搜索（需要网络连接）"""

    API_BASE = "https://zh.wikipedia.org/w/api.php"
    USER_AGENT = "EchoOfHer-SkillSystem/1.0"

    @classmethod
    async def search(cls, query: str, limit: int = 5) -> SearchResponse:
        resp = SearchResponse(query=query, source="维基百科")
        try:
            # 搜索
            search_params = {
                "action": "query", "list": "search", "srsearch": query,
                "srlimit": limit, "format": "json",
                "srprop": "snippet", "origin": "*",
            }
            url = cls.API_BASE + "?" + urllib.parse.urlencode(search_params)
            req = urllib.request.Request(url, headers={"User-Agent": cls.USER_AGENT})
            with urllib.request.urlopen(req, timeout=6) as r:
                data = json.loads(r.read().decode("utf-8"))

            search_results = data.get("query", {}).get("search", [])
            if not search_results:
                return resp

            # 获取摘要
            page_ids = [str(item["pageid"]) for item in search_results[:limit]]
            extract_params = {
                "action": "query", "pageids": "|".join(page_ids),
                "prop": "extracts", "exintro": "true", "explaintext": "true",
                "exsentences": "5", "format": "json", "origin": "*",
            }
            extract_url = cls.API_BASE + "?" + urllib.parse.urlencode(extract_params)
            req2 = urllib.request.Request(extract_url, headers={"User-Agent": cls.USER_AGENT})
            with urllib.request.urlopen(req2, timeout=6) as r2:
                extract_data = json.loads(r2.read().decode("utf-8"))
            pages = extract_data.get("query", {}).get("pages", {})

            for item in search_results[:limit]:
                page_id = str(item["pageid"])
                page_info = pages.get(page_id, {})
                extract = page_info.get("extract", "")
                snippet = cls._strip_html(item.get("snippet", ""))
                summary = extract or snippet

                title = item.get("title", "")
                url = f"https://zh.wikipedia.org/wiki/{urllib.parse.quote(title)}"
                relevance = LocalKnowledgeBase._calc_relevance_static(query, title, summary)

                resp.results.append(SearchResult(
                    title=title, snippet=summary[:500], url=url,
                    source="维基百科", relevance=relevance,
                ))

            resp.total = len(resp.results)
            resp.results.sort(key=lambda x: x.relevance, reverse=True)

        except Exception as e:
            log.warning(f"维基百科搜索失败: {e}")
            resp.error = str(e)

        return resp

    @staticmethod
    def _strip_html(text: str) -> str:
        text = re.sub(r'<span class="searchmatch">', '', text)
        text = re.sub(r'</span>', '', text)
        text = re.sub(r'<[^>]+>', '', text)
        return text.strip()


# ═══════════════════════════════════════════════════════
#  SerpAPI — Google 真实搜索（需要 API Key）
# ═══════════════════════════════════════════════════════

class SerpAPISearch:
    """SerpAPI Google 搜索，返回真实网页搜索结果"""

    API_URL = "https://serpapi.com/search"
    _api_key = None

    @classmethod
    def get_api_key(cls) -> str:
        if cls._api_key is None:
            cls._api_key = os.getenv("SERPAPI_KEY", "")
        return cls._api_key

    @classmethod
    def is_available(cls) -> bool:
        return bool(cls.get_api_key())

    @classmethod
    async def search(cls, query: str, limit: int = 5) -> SearchResponse:
        """使用 SerpAPI 进行 Google 搜索"""
        resp = SearchResponse(query=query, source="SerpAPI (Google)")

        api_key = cls.get_api_key()
        if not api_key:
            resp.error = "SerpAPI key 未配置"
            return resp

        try:
            params = {
                "q": query,
                "api_key": api_key,
                "engine": "google",
                "hl": "zh-cn",
                "gl": "cn",
                "num": min(limit * 2, 20),
            }

            url = f"{cls.API_URL}?{urllib.parse.urlencode(params)}"

            timeout = aiohttp.ClientTimeout(total=6, connect=3)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(url) as r:
                    if r.status != 200:
                        resp.error = f"SerpAPI 返回 HTTP {r.status}"
                        return resp
                    data = await r.json(content_type=None)

            # 解析有机搜索结果
            organic = data.get("organic_results", [])
            parsed_items = []
            for idx, item in enumerate(organic):
                title = item.get("title", "")
                snippet = item.get("snippet", "")
                link = item.get("link", "")
                if not title or not link:
                    continue
                # SerpAPI 偶尔返回 google.com/goto 跳转链：既不能引用，也无法判断是否官方域名
                if _is_google_redirect(link):
                    continue
                date_str = item.get("date", "")
                parsed_items.append({
                    "title": title,
                    "snippet": snippet,
                    "link": link,
                    "position": item.get("position", idx + 1),
                    "date": date_str,
                    "published": _parse_date(date_str),
                })

            if _wants_fresh(query):
                # 时效性查询：丢掉 7 天前的旧页面，再按发布时间倒序
                cutoff = datetime.now() - timedelta(days=7)
                kept = [x for x in parsed_items
                        if x["published"] is None or x["published"] >= cutoff]
                if kept:
                    parsed_items = kept
                parsed_items.sort(
                    key=lambda x: x["published"] or datetime.min, reverse=True)

                # 只保留同一天（±2天）的页面：跨日期的数据混用会导致数字互相打架
                dated = [x for x in parsed_items if x["published"]]
                if dated:
                    newest = max(x["published"] for x in dated)
                    bucket = [x for x in dated
                              if (newest - x["published"]).days <= 2]
                    if len(bucket) >= 2:
                        parsed_items = sorted(
                            bucket, key=lambda x: x["published"], reverse=True)

            for item in parsed_items[:limit]:
                relevance = max(0.3, 1.0 - (item["position"] - 1) * 0.1)
                snippet = item["snippet"]
                if item["date"]:
                    snippet = f"【{item['date']}】{snippet}"
                resp.results.append(SearchResult(
                    title=item["title"],
                    snippet=snippet,
                    url=item["link"],
                    source="SerpAPI",
                    relevance=relevance,
                    raw={"position": item["position"], "date": item["date"]},
                ))

            resp.total = data.get("search_information", {}).get("total_results", 0)

            if not resp.results:
                resp.error = "SerpAPI 未返回有效结果"

        except aiohttp.ClientError as e:
            resp.error = f"SerpAPI 网络错误: {e}"
            log.warning(f"SerpAPI 网络错误: {e}")
        except Exception as e:
            resp.error = f"SerpAPI 搜索失败: {e}"
            log.warning(f"SerpAPI 搜索失败: {e}")

        return resp


# ═══════════════════════════════════════════════════════
#  正文抽取：抓网页正文，而不是只用搜索摘要
# ═══════════════════════════════════════════════════════

PAGE_CACHE_TTL = 1800
PAGE_CACHE_MAX = 256
_PAGE_CACHE: dict[str, tuple[float, str]] = {}

_FETCH_TIMEOUT = 3.0
_FETCH_MAX_BYTES = 400_000
_FETCH_MAX_CHARS = 4000
_FETCH_UA = "Mozilla/5.0 (compatible; EchoOfHer/1.0; +https://localhost)"
# 保留域名/测试域名不联网：既有单测与本地假链接都落在这里
_RESERVED_HOSTS = (".example", "example.com", ".test", ".invalid", ".localhost", "localhost")

_NOISE_BLOCK_RE = re.compile(
    r"<(script|style|noscript|svg|template|iframe|head)\b[\s\S]*?</\1>", re.I)
_COMMENT_RE = re.compile(r"<!--[\s\S]*?-->")
_BODY_RE = re.compile(r"<body\b[^>]*>([\s\S]*?)</body>", re.I)
_ARTICLE_RE = re.compile(r"<(article|main)\b[^>]*>([\s\S]*?)</\1>", re.I)
_BLOCK_END_RE = re.compile(
    r"</?(?:p|div|br|li|ul|ol|tr|td|th|h[1-6]|section|article|main|header|footer|blockquote)\b[^>]*>",
    re.I)
_TAG_RE = re.compile(r"<[^>]+>")
_INLINE_WS_RE = re.compile(r"[ \t\u3000\xa0]+")
_MULTI_NL_RE = re.compile(r"\n{3,}")
_CHARSET_RE = re.compile(r"""charset\s*=\s*["']?\s*([\w-]+)""", re.I)


def _decode_html(raw: bytes, charset: str | None) -> str:
    for enc in (charset, "utf-8", "gb18030"):
        if not enc:
            continue
        try:
            return raw.decode(enc, errors="ignore")
        except LookupError:
            continue
    return raw.decode("utf-8", errors="ignore")


def _html_to_text(html: str, max_chars: int = _FETCH_MAX_CHARS) -> str:
    """去脚本/样式/标签，抽取正文纯文本；优先 <article>/<main> 容器。"""
    text = _COMMENT_RE.sub(" ", html or "")
    text = _NOISE_BLOCK_RE.sub(" ", text)

    m = _ARTICLE_RE.search(text)
    if m:
        text = m.group(2)
    else:
        m = _BODY_RE.search(text)
        if m:
            text = m.group(1)

    text = _BLOCK_END_RE.sub("\n", text)
    text = _TAG_RE.sub(" ", text)
    text = _html.unescape(text)
    text = _INLINE_WS_RE.sub(" ", text)

    lines = [ln.strip() for ln in text.splitlines()]
    # 丢掉导航/按钮/版权这类短行，正文行通常更长
    lines = [ln for ln in lines if len(ln) >= 8]
    text = "\n".join(lines)
    text = _MULTI_NL_RE.sub("\n\n", text).strip()
    return text[:max_chars]


async def fetch_page_text(
    url: str,
    timeout: float = _FETCH_TIMEOUT,
    max_chars: int = _FETCH_MAX_CHARS,
) -> str:
    """抓取单个网页正文；失败/超时/非 HTML 一律返回空串，由调用方回退摘要。"""
    link = (url or "").strip()
    if not link.lower().startswith(("http://", "https://")):
        return ""
    host = (urllib.parse.urlparse(link).netloc or "").lower()
    if any(h in host for h in _RESERVED_HOSTS):
        return ""

    cached = _PAGE_CACHE.get(link)
    if cached and time.time() - cached[0] < PAGE_CACHE_TTL:
        return cached[1]

    try:
        t = aiohttp.ClientTimeout(total=timeout, connect=min(2.0, timeout))
        async with aiohttp.ClientSession(timeout=t, headers={"User-Agent": _FETCH_UA}) as session:
            async with session.get(link, allow_redirects=True) as r:
                if r.status != 200:
                    return ""
                ctype = (r.headers.get("Content-Type") or "").lower()
                if "html" not in ctype and "text" not in ctype:
                    return ""
                raw = await r.content.read(_FETCH_MAX_BYTES)
                charset = r.charset
                if not charset:
                    head = raw[:2048].decode("latin-1", "ignore")
                    cm = _CHARSET_RE.search(head)
                    charset = cm.group(1) if cm else None
    except Exception as e:
        log.debug(f"正文抓取失败 {link}: {e}")
        return ""

    text = _html_to_text(_decode_html(raw, charset), max_chars)
    if len(_PAGE_CACHE) >= PAGE_CACHE_MAX:
        _PAGE_CACHE.pop(next(iter(_PAGE_CACHE)))
    _PAGE_CACHE[link] = (time.time(), text)
    return text


async def enrich_sources(
    results: list["SearchResult"],
    top_n: int = 3,
    max_chars: int = _FETCH_MAX_CHARS,
) -> int:
    """并行抓取前 top_n 条结果的正文并写回 result.content；返回成功条数。"""
    targets = [
        r for r in (results or [])
        if not getattr(r, "content", "")
        and (getattr(r, "url", "") or "").startswith(("http://", "https://"))
    ][:top_n]
    if not targets:
        return 0

    texts = await asyncio.gather(
        *(fetch_page_text(t.url, max_chars=max_chars) for t in targets),
        return_exceptions=True,
    )
    filled = 0
    for target, txt in zip(targets, texts):
        if isinstance(txt, str) and len(txt) > 60:
            target.content = txt
            filled += 1
    return filled


# ═══════════════════════════════════════════════════════
#  多跳检索：发现信息缺口后补查一次（最多 2 跳）
# ═══════════════════════════════════════════════════════

_COMPARE_HINT_RE = re.compile(r"(?:对比|比较|区别|差异|versus|vs\.?|VS)")
_COMPARE_SPLIT_RE = re.compile(r"(?:对比|比较|区别|差异|versus|vs\.?|VS|和|与|、|及)")
_KW_SPLIT_RE = re.compile(r"(?:对比|比较|区别|差异|versus|vs\.?|VS|和|与|及|的|在|中|里)")
_KW_RE = re.compile(r"[A-Za-z][A-Za-z0-9.+_\-]{1,30}|[\u4e00-\u9fff]{2,}")
_GAP_NOISE = {
    "什么", "怎么", "如何", "为什么", "一下", "这个", "那个", "帮我", "请",
    "介绍", "详细", "相关", "资料", "信息", "以及", "还有", "并且", "区别",
    "差异", "对比", "比较", "分别", "各自",
}
_GAP_NOISE_RE = re.compile(r"(?:官方|来源|文档|链接|引用|说明|重点|给出|帮我|请|查一下)")


def _comparison_entities(query: str) -> list[str]:
    """把「A 和 B 的区别」拆成实体列表，用于分实体补查。"""
    ents: list[str] = []
    for part in _COMPARE_SPLIT_RE.split(query or ""):
        seg = re.split(r"[，,。；;！!？?]", part)[0].strip()
        seg = re.sub(r"^(?:一下|帮我|请|查一下|说明|重点)\s*", "", seg)
        seg = re.sub(r"[的之]\s*$", "", seg).strip(" 　")
        if seg in _GAP_NOISE:
            continue
        if 2 <= len(seg) <= 40:
            ents.append(seg)
    return list(dict.fromkeys(ents))


def is_comparison_query(query: str) -> bool:
    q = query or ""
    return bool(_COMPARE_HINT_RE.search(q)) or len(_comparison_entities(q)) >= 2


def _query_keywords(query: str) -> list[str]:
    kws: list[str] = []
    for chunk in _KW_SPLIT_RE.split(query or ""):
        for tok in _KW_RE.findall(chunk):
            tok = tok.strip("._-+ ")
            if len(tok) < 2 or tok.lower() in _GAP_NOISE or _GAP_NOISE_RE.search(tok):
                continue
            kws.append(tok)
    return list(dict.fromkeys(kws))


def build_gap_queries(
    query: str,
    results: list["SearchResult"],
    max_queries: int = 2,
) -> list[str]:
    """首轮结果没覆盖到的关键词 → 生成补充查询；对比类问题按实体拆开补查。"""
    q = (query or "").strip()
    if not q:
        return []

    corpus = " ".join(
        f"{getattr(r, 'title', '')} {getattr(r, 'snippet', '')} {getattr(r, 'content', '')}".lower()
        for r in (results or [])
    )
    keywords = _query_keywords(q)
    uncovered = [k for k in keywords if k.lower() not in corpus]
    entities = _comparison_entities(q)
    entities = entities if len(entities) >= 2 else []

    out: list[str] = []
    if entities:
        supplement = " ".join(k for k in uncovered if k not in entities)[:60]
        for ent in entities[:max_queries]:
            out.append(f"{ent} {supplement}".strip() if supplement else f"{ent} 详细介绍")
    elif uncovered:
        out.append(f"{q} {' '.join(uncovered[:3])}".strip())

    normalized_query = re.sub(r"\s+", " ", q).strip().lower()
    seen: set[str] = set()
    final: list[str] = []
    for cand in out:
        cand = re.sub(r"\s+", " ", cand).strip()
        key = cand.lower()
        if not key or key == normalized_query or key in seen:
            continue
        seen.add(key)
        final.append(cand)
    return final[:max_queries]


def rank_results(results: list["SearchResult"], fresh: bool = False) -> list["SearchResult"]:
    """标注来源可信度并排序：时效查询保持时间序，其它查询让高可信来源轻微上浮。"""
    for item in results:
        score, label = score_credibility(getattr(item, "url", "") or "")
        item.credibility = score
        item.credibility_label = label
    if not fresh and len(results) > 1:
        results.sort(
            key=lambda r: getattr(r, "relevance", 1.0) + 0.15 * getattr(r, "credibility", 0.5),
            reverse=True,
        )
    return results


# ═══════════════════════════════════════════════════════
#  统一搜索接口
# ═══════════════════════════════════════════════════════

# 单个搜索源只返回极少数结果时继续尝试后续源，
# 避免一次超时就把整轮搜索锁死在 1 条素材上
MIN_USEFUL_RESULTS = 3


async def web_search(
    query: str,
    limit: int = 5,
    sources: list[str] | None = None,
) -> SearchResponse:
    """
    统一搜索接口

    按顺序尝试搜索源并合并去重：
    - 结果达到 MIN_USEFUL_RESULTS 条就停止，避免多余请求与计费；
    - 首个源失败或结果过少时继续尝试后续源，而不是直接返回残缺结果；
    - 相同查询 30 分钟内走缓存，避免重复计费与重复等待。

    默认优先级：SerpAPI（有key时）→ 本地知识库 → 维基百科
    """
    cache_key = (
        re.sub(r"\s+", "", query).lower(),
        limit,
        tuple(sources) if sources else None,
    )
    cached = _SEARCH_CACHE.get(cache_key)
    if cached and time.time() - cached[0] < SEARCH_CACHE_TTL:
        resp = copy.copy(cached[1])
        resp.results = list(cached[1].results)
        log.info(f"搜索命中缓存：{query}")
        return resp

    if sources is None:
        # 如果配置了 SerpAPI key，优先使用真实搜索
        if SerpAPISearch.is_available():
            sources = ["serpapi", "local_kb", "wikipedia"]
        else:
            sources = ["local_kb", "wikipedia"]

    last_error = ""
    merged: list[SearchResult] = []
    seen: set[str] = set()
    used_sources: list[str] = []

    for source in sources:
        try:
            if source == "local_kb":
                result = LocalKnowledgeBase.search(query, limit)
            elif source == "wikipedia":
                result = await WikipediaSearch.search(query, limit)
            elif source == "serpapi":
                result = await SerpAPISearch.search(query, limit)
            else:
                continue

            if result.error:
                last_error = result.error
            if result.results:
                used_sources.append(result.source or source)
            for item in result.results:
                key = (getattr(item, "url", "") or item.title).strip().lower()
                if not key or key in seen:
                    continue
                seen.add(key)
                merged.append(item)
            if len(merged) >= MIN_USEFUL_RESULTS:
                break

        except Exception as e:
            log.warning(f"搜索源 {source} 失败: {e}")
            last_error = str(e)

    if not merged:
        return SearchResponse(query=query, error=last_error or "未找到相关结果")

    merged = merged[: max(limit, MIN_USEFUL_RESULTS)]

    # 标注来源可信度；非时效查询让高可信来源轻微上浮，时效查询保持时间序
    rank_results(merged, fresh=_wants_fresh(query))

    resp = SearchResponse(
        query=query,
        results=merged,
        total=len(merged),
        source=" + ".join(used_sources),
    )
    _remember(cache_key, resp)
    return resp


# 补充 LocalKnowledgeBase 的静态方法
def _calc_relevance_static(query: str, title: str, snippet: str) -> float:
    score = 0.5
    query_lower = query.lower()
    title_lower = title.lower()
    snippet_lower = snippet.lower()
    if query_lower in title_lower:
        score += 0.3
    query_words = [w for w in re.findall(r'[\w\u4e00-\u9fff]+', query_lower) if len(w) > 1]
    if query_words:
        title_hits = sum(1 for w in query_words if w in title_lower)
        score += 0.15 * (title_hits / len(query_words))
        snippet_hits = sum(1 for w in query_words if w in snippet_lower)
        score += 0.1 * (snippet_hits / len(query_words))
    if len(snippet) > 200:
        score += 0.05
    return min(1.0, score)


LocalKnowledgeBase._calc_relevance_static = staticmethod(_calc_relevance_static)
