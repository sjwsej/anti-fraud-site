"""反诈题库生成（确定性抽取，无 AI / 无大模型）。

题目不再是对原文句子的正误判断，而是输出「具体事件的简单描述」，
让用户做出两类判断（均依据官方原文，满足“以官方原文为准”的合规要求）：

  - judge（判断行为正确性）：给出一个具体骗局情景，问该做法是否合法/安全/应当做。
      选项固定为「正确 / 错误」，答案由情景性质决定。
  - type （判断违法类型）  ：给出同一情景，问该行为属于哪一类违法/诈骗活动。
      选项为「正确类型 + 3 个干扰类型」，答案即该官方归类。

题型与归类均由文章关键词确定性判定，不调用任何大模型、不联网杜撰。
"""
import re
import random

import src.database as db


# 公安部高发电信网络诈骗类型（关键词 → 典型行为描述，用于构造情景题）。
# behavior：描述一个具体的骗局事件，作为题干情景。
FRAUD_TYPES = [
    {
        "key": "brush", "label": "刷单返利类",
        "keywords": ["刷单", "返利", "兼职", "垫付", "刷销量", "做任务"],
        "behavior": "在网上看到“足不出户、日赚千元”的刷单兼职广告，先小额返利获取信任，"
                    "随后被要求大额垫资刷单才能提现",
    },
    {
        "key": "invest", "label": "虚假投资理财类",
        "keywords": ["投资", "理财", "炒股", "虚拟货币", "保本高收益", "荐股", "炒股群"],
        "behavior": "被拉入投资交流群，看到“老师”推荐保本高收益项目，按要求向指定平台充值炒币、炒股",
    },
    {
        "key": "ecom", "label": "冒充电商物流客服类",
        "keywords": ["客服", "退款", "理赔", "快递", "物流", "质量问题", "双倍赔", "包裹"],
        "behavior": "接到自称电商或物流客服的电话，称你购买的商品有质量问题可退款理赔，"
                    "但需先转账“保证金”才能办理",
    },
    {
        "key": "police", "label": "冒充公检法类",
        "keywords": ["安全账户", "涉嫌洗钱", "涉嫌犯罪", "通缉令", "协助调查", "资金清查", "洗黑钱"],
        "behavior": "接到自称“公安/检察院”的来电，称你涉嫌洗钱犯罪，要求将资金转到“安全账户”配合调查",
    },
    {
        "key": "credit", "label": "虚假征信类",
        "keywords": ["征信", "注销", "校园贷", "网贷", "账户异常", "影响信用", "银监会"],
        "behavior": "接到自称“银监会/金融客服”的电话，称你开通的网贷额度需注销，否则影响个人征信，"
                    "要求转账“清空额度”",
    },
    {
        "key": "loan", "label": "虚假贷款类",
        "keywords": ["贷款", "放款", "无抵押", "低息", "解冻费", "刷流水", "秒到"],
        "behavior": "在网上申请无抵押低息贷款，对方以“刷流水”“解冻费”“保证金”为由要求先转账",
    },
    {
        "key": "friend", "label": "冒充领导熟人类",
        "keywords": ["领导", "老板", "熟人", "亲戚", "借钱", "急用", "董事长"],
        "behavior": "收到“领导/熟人”的即时消息，称遇到急事需借钱周转，要求向指定账户转账",
    },
    {
        "key": "game", "label": "网络游戏产品虚假交易类",
        "keywords": ["游戏", "装备", "账号", "充值", "低价", "交易", "皮肤"],
        "behavior": "在游戏交易平台看到低价出售稀有装备或账号的广告，付款后被要求先交“解冻费”才能提货",
    },
    {
        "key": "love", "label": "婚恋交友类（杀猪盘）",
        "keywords": ["婚恋", "交友", "网恋", "杀猪盘", "相亲", "恋爱", "脱单"],
        "behavior": "在婚恋交友平台结识“恋人”，对方诱导你到虚假投资平台一起“理财赚钱”",
    },
    {
        "key": "generic", "label": "电信网络诈骗类（其他）",
        "keywords": [],
        "behavior": "接到陌生来电或信息，对方以各种理由要求你向陌生账户转账汇款",
    },
]


def classify(news):
    """根据标题+正文关键词，判定该资讯归属的诈骗类型。返回 FRAUD_TYPES 中的一项。"""
    text = (news.get("title", "") or "") + " " + (news.get("content") or "")
    best, best_n = FRAUD_TYPES[-1], 0  # 默认兜底为 generic
    for ft in FRAUD_TYPES:
        if not ft["keywords"]:
            continue
        n = sum(1 for kw in ft["keywords"] if kw in text)
        if n > best_n:
            best_n, best = n, ft
    return best


def _snippet(text, n=80):
    text = re.sub(r"\s+", " ", (text or "")).strip()
    return text[:n]


# 用于从正文中抽取「具体事件句」的强信号词：必须是具体的诈骗/欺骗类不法行为动词。
# 故意排除「犯罪/违法/侵犯/走私/贩卖」等泛词——它们常出现在政策白皮书里（如
# "犯罪预防"），会导致把政策句误判为违法案情、答错。只有命中下列强信号才出题。
EVENT_KEYWORDS = [
    "诈骗", "冒充", "刷单", "返利", "垫付", "洗钱", "转账", "贷款", "网贷", "征信",
    "安全账户", "钓鱼", "虚假诉讼", "伪造", "诱骗", "勒索", "传销", "盗刷", "信用卡",
    "内幕交易", "非法集资", "合同诈骗", "恶意诉讼", "兼职刷单", "客服退款", "理赔",
    "荐股", "杀猪盘", "裸聊", "刷流水", "解冻费", "虚假充值", "冒充客服", "网贷额度",
]


def _short_title(news, n=28):
    """取标题前 n 字作为「案例名」锚点，使每道题关联到具体真实案例，避免同类诈骗题干雷同。"""
    t = re.sub(r"\s+", " ", (news.get("title", "") or "")).strip()
    t = t.strip("《》").strip()  # 去掉标题自带书名号，避免题干出现《《…》》
    if not t:
        return "未命名案例"
    return t[:n] + ("…" if len(t) > n else "")


def extract_event(content, n=90):
    """从正文中抽取一句最能代表「具体违法/诈骗事件」的话，作为题目情景。

    返回 (事件句, 信号分)。信号分=句中 EVENT_KEYWORDS 命中数；
    若没有任何信号词，返回 ('', 0)，调用方据此跳过该篇（避免对普法白皮书等
    非案情内容强行出「是否违法」的题而答错）。
    """
    if not content:
        return "", 0
    sents = re.split(r"[。！？\n;；]", re.sub(r"\s+", " ", content))
    best, best_sc = "", 0
    for s in sents:
        s = s.strip()
        if len(s) < 8:
            continue
        sc = sum(1 for k in EVENT_KEYWORDS if k in s)
        if sc > best_sc or (sc == best_sc and len(s) > len(best)):
            best, best_sc = s, sc
    if not best:
        for s in sents:
            s = s.strip()
            if len(s) >= 8:
                best = s
                break
    # 去掉部分站点正文里混入的面包屑前缀（如 "新闻 新闻频道 > 法治新闻 "）
    best = re.sub(r"^新闻\s+新闻频道\s*>\s*法治新闻\s*", "", best or "")
    best = best.strip()
    return best[:n], best_sc


def _distractors(correct_label, k=3):
    pool = [f["label"] for f in FRAUD_TYPES if f["label"] != correct_label]
    if len(pool) <= k:
        return pool
    return random.sample(pool, k)


def _qcount_for(source_key, quiz_cfg):
    # 当前数据源均为案例类（case），默认按案例题量区间出题
    lo, hi = (3, 5)
    if quiz_cfg:
        short = quiz_cfg.get("questions_short")
        case = quiz_cfg.get("questions_case")
        if case:
            lo, hi = case[0], case[1]
        elif short:
            lo, hi = short[0], short[1]
    return lo, hi


def build_questions(news, quiz_cfg=None):
    """为单篇资讯构造题目（纯函数，不读写数据库）。返回题目 dict 列表。

    关键改动：不再套用「按诈骗类型固定的行为模板」（会导致同类文章题干雷同、
    用户反复看到同一题），而是从每篇文章**真实正文**中抽取具体事件句作为情景，
    因此每道题都对应一条不同的真实案例，自然消除重复。
    """
    text = news.get("content") or ""
    if len(text) < 20:
        return []
    # 抽取真实事件；无任何违法/诈骗信号词则跳过（避免对普法白皮书等强行出题而答错）
    event, score = extract_event(text)
    if score == 0 or not event:
        return []

    ft = classify(news)
    label = ft["label"]
    case = _short_title(news)  # 案例名锚点：关联到具体真实案例
    src_ref = f"依据官方原文《{news.get('title', '')}》"

    # —— 判断行为正确性的多种情景（基于真实事件，答案由性质决定） ——
    label_note = "" if label == FRAUD_TYPES[-1]["label"] else f"（{label}）"
    judge_variants = [
        {
            "stem": f"案例《{case}》中报道：{event}。这一做法是否合法合规、是否应当效仿？",
            "answer": "错误",
            "rationale": f"该情形涉嫌违法违规{label_note}，切勿参与或效仿。{src_ref}。",
        },
        {
            "stem": f"如果发现有人实施上述行为，是否应当及时报警或向有关部门举报？",
            "answer": "正确",
            "rationale": f"发现{label}等违法犯罪行为应及时报警举报，保护自己和他人。{src_ref}。",
        },
        {
            "stem": f"面对此类情形，若对方要求你转账、提供银行卡或验证码以“自证清白/解冻”，是否应当照做？",
            "answer": "错误",
            "rationale": f"公检法及正规机构不会要求转账或索要验证码，这极可能是诈骗话术。{src_ref}。",
        },
        {
            "stem": f"若收到对方发来的私人链接或二维码要求点击处理，是否应当直接点击？",
            "answer": "错误",
            "rationale": f"陌生私人链接、二维码多为钓鱼陷阱，应通过官方渠道核实，勿盲目点击。{src_ref}。",
        },
    ]

    # —— 判断违法类型（仅当能明确归到具体诈骗类型时才出，避免硬凑） ——
    pool = []
    pool.append(judge_variants[0])
    if label != FRAUD_TYPES[-1]["label"]:  # 非兜底类才出类型题
        type_q = {
            "stem": f"案例《{case}》中报道：{event}。该情形属于下列哪一类违法或诈骗活动？",
            "answer": label,
            "rationale": f"该行为属于{label}。{src_ref}。",
            "q_type": "type",
            "options": [label] + _distractors(label, 3),
        }
        random.shuffle(type_q["options"])
        pool.append(type_q)
    for j in judge_variants[1:]:
        pool.append(j)

    lo, hi = _qcount_for(news.get("source", ""), quiz_cfg)
    target = min(max(lo, 1), hi, len(pool))
    chosen = pool[:target]

    out = []
    for q in chosen:
        item = {
            "stem": q["stem"],
            "answer": q["answer"],
            "rationale": q["rationale"],
            "source_paragraph": event,
            "q_type": q.get("q_type", "judge"),
            "options": q.get("options"),
        }
        out.append(item)
    return out


def generate_for_news(news, quiz_cfg=None, force=False, seen=None):
    """为单篇资讯生成题目并入库。force=True 时先清空旧题再生成。

    seen 为可跨资讯共享的「已生成题干集合」，用于在本轮生成中跨文章去重，
    避免同类诈骗（相同 behavior 模板）产出大量重复题干。返回本次新增题目数。
    """
    if not force and db.get_questions_by_news(news["id"]):
        return 0
    if force:
        db.delete_questions_by_news(news["id"])
    built = build_questions(news, quiz_cfg)
    added = 0
    for q in built:
        stem = q["stem"]
        # 去重：题干已入库、或本轮已生成过 → 跳过，避免重复出题
        if db.question_stem_exists(stem):
            continue
        if seen is not None and stem in seen:
            continue
        db.insert_question(
            news["id"], stem, q["answer"], q["rationale"],
            q.get("source_paragraph", ""), q["q_type"], q.get("options"), validated=1,
        )
        added += 1
        if seen is not None:
            seen.add(stem)
    if added:
        db.set_news_has_questions(news["id"])
    db.log("INFO", "QUIZGEN", f"资讯 #{news['id']} 新增题目 {added} 道（情景题，无 AI；已去重）")
    return added


def generate_for_all(cfg_path, force=False):
    """为全部资讯生成题库。返回总题目数。"""
    from src.crawler import load_config

    cfg = load_config(cfg_path)
    quiz_cfg = cfg.get("quiz", {})
    news_list = db.search_news(only_with_questions=False, limit=10000)
    seen = set()  # 跨文章共享，确保整轮生成无重复题干
    total = 0
    for n in news_list:
        total += generate_for_news(n, quiz_cfg, force=force, seen=seen)
    return total
