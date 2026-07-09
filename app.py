"""反诈学习网站 · Streamlit 前端

页面（侧边栏导航）：
  1. 资讯浏览   - 列表 + 搜索 + 摘要卡片 + 点击直接跳转官方原文 + 展示资讯 ID
  2. 反诈答题    - 情景判断题（判断行为正确性 / 判断违法类型）、即时判分、展示解析与原文依据
  3. 我的统计   - 会话进度（正确率/累计/错题）+ 错题原文回顾
  4. 溯源查询   - 输入资讯 ID，核验原文与哈希

对应修正后计划书 4.4 / 4.5：无注册登录、进度按浏览器会话隔离存储。
"""
import os
import re
import json
import html as _html

import streamlit as st

import src.database as db
import src.exporter as exporter
import src.scheduler as scheduler

CONFIG_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "config", "sources.yaml"
)

# 各分区标题与简介（用于顶部 hero 横幅）
SECTIONS = {
    "资讯浏览": ("资讯浏览", "权威反诈案例摘要，点击标题直达官方原文核验"),
    "反诈答题": ("情景答题", "基于真实案例的判断题与类型题，边学边练"),
    "我的统计": ("我的学习统计", "本机答题进度与错题回顾，数据不离开你的设备"),
    "溯源查询": ("内容溯源核验", "凭资讯 ID 核对官方原文与内容哈希，防篡改"),
}

# 启动后台定时调度（单例：每次脚本重跑都会走到这里，但已在跑则跳过）
scheduler.start_scheduler(CONFIG_PATH)


# ---------------- 全局样式（克制、清爽的可信蓝主题） ----------------
def apply_style():
    st.markdown(
        """
        <style>
        :root{
          --bg:#eef2f7; --card:#ffffff; --ink:#1f2a37; --muted:#6b7785;
          --line:#e6ebf2; --primary:#1f6fb2; --primary-700:#155a92;
          --accent:#0fa3a3; --danger:#d9534f; --ok:#2e9e6b;
        }
        html, body, .stApp{ background:var(--bg) !important; }
        .block-container{ padding-top:1.1rem; max-width:1100px; }

        /* 侧边栏：沉稳深蓝，白字 */
        [data-testid="stSidebar"]{ background:#13395f !important; }
        [data-testid="stSidebar"] h1,
        [data-testid="stSidebar"] h2,
        [data-testid="stSidebar"] h3,
        [data-testid="stSidebar"] .stMarkdown{ color:#eaf2fb !important; }
        [data-testid="stSidebar"] hr{ border-color:rgba(255,255,255,.15); }

        /* 侧边栏导航：白色胶囊按键（选中=白底深字，未选中=白描边） */
        [data-testid="stSidebar"] [role="radiogroup"]{
          display:flex !important; flex-direction:column !important; gap:8px !important; }
        [data-testid="stSidebar"] .stRadio > div{ background:transparent !important; }
        [data-testid="stSidebar"] .stRadio label{
          display:block !important; width:100% !important;
          box-sizing:border-box;
          color:#eaf2fb !important;
          background:rgba(255,255,255,.06);
          border:1px solid rgba(255,255,255,.28);
          border-radius:10px !important;
          padding:.5rem .75rem !important;
          margin:0 !important;
          font-size:.95rem;
          cursor:pointer;
          transition:.15s;
        }
        [data-testid="stSidebar"] .stRadio label:hover{
          background:rgba(255,255,255,.16) !important;
          color:#ffffff !important;
          border-color:rgba(255,255,255,.55) !important;
        }
        [data-testid="stSidebar"] .stRadio label:has(input:checked){
          background:#ffffff !important;
          color:#13395f !important;
          border-color:#ffffff !important;
          font-weight:700 !important;
        }
        /* 隐藏原生圆点，改用整块胶囊表达选中态，更干净 */
        [data-testid="stSidebar"] .stRadio label input[type="radio"]{ display:none !important; }

        /* 顶部 hero 横幅 */
        .hero{ background:linear-gradient(120deg,#155a92,#1f6fb2 58%,#0fa3a3);
          border-radius:16px; padding:1.05rem 1.4rem; color:#fff; margin-bottom:1.1rem;
          box-shadow:0 6px 18px rgba(21,90,146,.18); }
        .hero h1{ color:#fff; margin:0; font-size:1.5rem; letter-spacing:.5px; }
        .hero p{ color:#dbeafe; margin:.3rem 0 0; font-size:.92rem; }
        .hero .shield{ font-size:1.45rem; margin-right:.4rem; vertical-align:-2px; }

        /* 区块标题 */
        h1, h2, h3{ color:#15233a !important; }

        /* 资讯卡片 */
        .news-card{ background:var(--card); border:1px solid var(--line);
          border-left:4px solid var(--primary);
          border-radius:14px; padding:.95rem 1.1rem; margin:.7rem 0;
          box-shadow:0 1px 3px rgba(16,24,40,.07); transition:.18s; }
        .news-card:hover{ box-shadow:0 4px 14px rgba(16,24,40,.12); transform:translateY(-1px); }
        .news-meta{ display:flex; gap:.5rem; align-items:center; flex-wrap:wrap; margin-bottom:.4rem; }
        .chip{ background:#e7f0f9; color:var(--primary-700); font-size:.74rem; font-weight:700;
          padding:.12rem .55rem; border-radius:999px; }
        .src-tag{ background:#e8f6f6; color:#0b7d7d; font-size:.74rem; font-weight:600;
          padding:.12rem .55rem; border-radius:999px; }
        .date-tag{ color:var(--muted); font-size:.76rem; }
        .news-title{ display:block; font-size:1.05rem; font-weight:700; color:var(--ink);
          text-decoration:none; margin:.2rem 0 .35rem; line-height:1.4; }
        .news-title:hover{ color:var(--primary); }
        .news-brief{ color:#3f4a57; font-size:.9rem; line-height:1.65; margin-bottom:.55rem; }
        .news-go{ display:inline-block; color:var(--primary); font-weight:600; font-size:.85rem;
          text-decoration:none; border:1px solid var(--primary); padding:.28rem .75rem; border-radius:8px; }
        .news-go:hover{ background:var(--primary); color:#fff; }

        /* 答题卡片 */
        .quiz-card{ background:var(--card); border:1px solid var(--line); border-radius:14px;
          padding:1.1rem 1.3rem; margin:.8rem 0 1rem; box-shadow:0 1px 3px rgba(16,24,40,.07); }
        .quiz-tag{ display:inline-block; font-size:.74rem; font-weight:700; color:#fff;
          background:var(--accent); padding:.15rem .6rem; border-radius:999px; margin-bottom:.5rem; }
        .quiz-stem{ font-size:1.12rem; font-weight:700; color:var(--ink); line-height:1.55; }

        /* 按钮 */
        .stButton>button{ background:var(--primary) !important; color:#fff !important;
          border:none !important; border-radius:10px !important; padding:.5rem 1.3rem !important;
          font-weight:600 !important; transition:.15s; }
        .stButton>button:hover{ background:var(--primary-700) !important;
          box-shadow:0 3px 10px rgba(21,90,146,.25); }
        .stButton>button:focus{ outline:none !important; }

        /* 指标卡片 */
        [data-testid="stMetric"]{ background:var(--card); border:1px solid var(--line);
          border-radius:12px; padding:.7rem .9rem; box-shadow:0 1px 3px rgba(16,24,40,.06); }

        /* 提示框圆角 */
        [data-testid="stAlert"]{ border-radius:12px !important; }
        </style>
        """,
        unsafe_allow_html=True,
    )


def hero(title, tagline):
    st.markdown(
        f"""
        <div class="hero">
          <h1><span class="shield">🛡️</span>{_html.escape(title)}</h1>
          <p>{_html.escape(tagline)}</p>
        </div>
        """,
        unsafe_allow_html=True,
    )


def esc(s):
    return _html.escape(str(s if s is not None else ""), quote=True)


# ---------------- 答题进度（按浏览器会话隔离） ----------------
def get_progress():
    """返回当前浏览器会话的答题进度，存于 st.session_state。

    部署到服务器后，每个访客独立计数、互不干扰，无需登录。
    进度仅保存在会话中（关闭标签页即清空），不上传服务器、不写入磁盘。
    """
    if "progress" not in st.session_state:
        st.session_state.progress = {
            "answered": 0,
            "correct": 0,
            "wrong_ids": [],
            "answered_qids": [],
        }
    return st.session_state.progress


# ---------------- 工具：提取摘要 ----------------
def brief_intro(content, n=140):
    """从正文中提取一段简短摘要（去空白、截断），用于资讯列表页。"""
    if not content:
        return "（暂无内容摘要）"
    text = re.sub(r"\s+", " ", content).strip()
    if len(text) <= n:
        return text
    return text[:n] + "…"


def news_card_html(n):
    """渲染单条资讯为样式化卡片（标题与官方链接均可点击跳转）。"""
    title = esc(n.get("title", ""))
    brief = esc(brief_intro(n.get("content", "")))
    src = esc(n.get("source_label", ""))
    date = esc(n.get("publish_time") or "未知")
    url = esc(n.get("url", ""))
    return f"""
    <div class="news-card">
      <div class="news-meta">
        <span class="chip">ID {n.get('id')}</span>
        <span class="src-tag">{src}</span>
        <span class="date-tag">{date}</span>
      </div>
      <a class="news-title" href="{url}" target="_blank" rel="noopener">{title}</a>
      <div class="news-brief">{brief}</div>
      <a class="news-go" href="{url}" target="_blank" rel="noopener">前往官方原文查看全文 ↗</a>
    </div>
    """


# ---------------- 页面：资讯浏览 ----------------
def page_news():
    kw = st.text_input("搜索关键词（标题/正文）", placeholder="如：刷单、冒充客服、杀猪盘")
    only_q = st.checkbox("只看已生成题库的资讯")
    news_list = db.search_news(keyword=kw, only_with_questions=only_q, limit=300)

    if not news_list:
        st.info("暂无资讯。系统会按周期自动抓取官方内容，请稍后再来查看。")
        return

    st.caption("列表仅展示摘要，点击标题或“前往官方原文”即可直接跳转到官方页面查看全文并核验。")
    cards = "".join(news_card_html(n) for n in news_list)
    st.markdown(cards, unsafe_allow_html=True)


# ---------------- 页面：答题 ----------------
def _show_quiz_stats():
    p = get_progress()
    rate = (p["correct"] / p["answered"] * 100) if p["answered"] else 0
    c1, c2, c3 = st.columns(3)
    c1.metric("已答题数", p["answered"])
    c2.metric("答对", p["correct"])
    c3.metric("当前正确率", f"{rate:.0f}%")
    st.caption("学习记录仅保存在你的浏览器会话中，不会上传服务器，也不与其他访客共享。")


def page_quiz():
    p = get_progress()

    # session_state 持有当前题目与结果（避免重复 rerun 引发前端 removeChild 报错）
    for k in ("qz_qid", "qz_result", "qz_choice"):
        if k not in st.session_state:
            st.session_state[k] = None
    qid = st.session_state.qz_qid

    def pick_new():
        st.session_state.qz_qid = None
        st.session_state.qz_result = None
        st.session_state.qz_choice = None

    def on_submit():
        q = db.get_question(st.session_state.qz_qid)
        if not q:
            pick_new()
            return
        p2 = get_progress()
        p2["answered"] += 1
        if st.session_state.qz_qid not in p2["answered_qids"]:
            p2["answered_qids"].append(st.session_state.qz_qid)
        choice = st.session_state.get("qz_choice")
        is_correct = (choice == q["answer"])
        if is_correct:
            p2["correct"] += 1
        else:
            if q["news_id"] not in p2["wrong_ids"]:
                p2["wrong_ids"].append(q["news_id"])
        st.session_state.qz_result = {
            "correct": is_correct,
            "answer": q["answer"],
            "rationale": q["rationale"],
            "source_paragraph": q.get("source_paragraph", ""),
            "news_url": (db.get_news(q["news_id"]) or {}).get("url", ""),
            "q_type": q["q_type"],
        }

    def on_next():
        pick_new()

    # 取题（库空或本轮做完则提示）
    if qid is None:
        q = db.get_random_question(exclude_ids=p.get("answered_qids", []))
        if not q:
            st.info("题库为空或本机已完成本轮全部题目。系统每 6 小时自动补充最新官方题目，稍后再来即可。")
            _show_quiz_stats()
            return
        st.session_state.qz_qid = q["id"]
        qid = q["id"]

    q = db.get_question(qid)
    if not q:
        pick_new()
        q = db.get_random_question(exclude_ids=p.get("answered_qids", []))
        if not q:
            st.info("题目已更新，请刷新后再试。")
            _show_quiz_stats()
            return
        st.session_state.qz_qid = q["id"]
        qid = q["id"]

    news = db.get_news(q["news_id"])
    tag = "违法类型判断" if q["q_type"] == "type" else "行为正确性判断"
    st.markdown(
        f"""
        <div class="quiz-card">
          <span class="quiz-tag">{esc(tag)}</span>
          <div class="quiz-stem">{esc(q["stem"])}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    if news:
        st.caption(f"来源：{news['source_label']}　（题目依据官方原文生成，以原文为准）")

    # 题型决定选项
    if q["q_type"] == "type":
        try:
            opts = json.loads(q["options"]) if q.get("options") else []
        except Exception:
            opts = []
        question_label = "请选择对应的违法 / 诈骗类型："
    else:
        opts = ["正确", "错误"]
        question_label = "你的判断："
        st.caption("正确＝合法 / 安全 / 应当做；错误＝违法 / 有风险 / 不应做")

    answered = st.session_state.qz_result is not None
    st.radio(question_label, opts, key="qz_choice", disabled=answered, horizontal=True)

    if not answered:
        st.button("提交答案", key="qz_submit", on_click=on_submit)
    else:
        res = st.session_state.qz_result
        if res["correct"]:
            st.success("✅ 回答正确！")
        else:
            st.error(f"❌ 回答错误。正确答案：**{res['answer']}**")
        with st.expander("查看解析与原文依据", expanded=True):
            st.markdown(f"**解析**：{res['rationale']}")
            if res.get("source_paragraph"):
                st.markdown(f"**原文摘要**：{res['source_paragraph']}")
            if res.get("news_url"):
                st.markdown(f"[核对官方原文]({res['news_url']})")
        st.button("下一题", key="qz_next", on_click=on_next)

    _show_quiz_stats()


# ---------------- 页面：我的统计 ----------------
def page_stats():
    p = get_progress()
    rate = (p["correct"] / p["answered"] * 100) if p["answered"] else 0
    c1, c2, c3 = st.columns(3)
    c1.metric("累计答题", p["answered"])
    c2.metric("答对", p["correct"])
    c3.metric("正确率", f"{rate:.0f}%")

    st.subheader("错题原文回顾")
    wrong_ids = p.get("wrong_ids", [])
    if not wrong_ids:
        st.info("暂无错题，继续保持！")
        return
    for nid in wrong_ids:
        n = db.get_news(nid)
        if not n:
            continue
        with st.expander(f"错题原文（资讯 ID {n['id']}）：{n['title']}"):
            st.markdown(n["content"])
            st.markdown(f"[官方原文链接]({n['url']})")


# ---------------- 页面：溯源查询 ----------------
def page_trace():
    nid = st.number_input("输入资讯 ID", min_value=1, step=1, value=1)
    if st.button("查询"):
        news = db.get_news(nid)
        if not news:
            st.warning("未找到该 ID 的资讯。可在“资讯浏览”页查看每篇文章的资讯 ID。")
            return
        st.subheader(news["title"])
        st.markdown(f"**来源**：{news['source_label']}　**发布时间**：{news['publish_time']}")
        st.markdown(f"**官方链接**：{news['url']}")
        st.markdown(f"**内容哈希**：`{news['content_hash']}`")
        st.markdown(news["content"])
        res = exporter.verify_hash(nid)
        if res:
            ok, stored, current = res
            if ok:
                st.success("哈希校验通过：本地内容与入库时一致，未被篡改。")
            else:
                st.error("哈希不一致：内容可能已被修改！")


# ---------------- 主程序 ----------------
def main():
    st.set_page_config(page_title="反诈学习站", layout="wide")
    db.init_db()
    apply_style()

    st.sidebar.title("反诈学习站")
    st.sidebar.caption("内部公益 · 本地/内网部署 · 内容均溯源官方")
    choice = st.sidebar.radio(
        "导航", ["资讯浏览", "反诈答题", "我的统计", "溯源查询"]
    )

    title, tagline = SECTIONS[choice]
    hero(title, tagline)

    if choice == "资讯浏览":
        page_news()
    elif choice == "反诈答题":
        page_quiz()
    elif choice == "我的统计":
        page_stats()
    elif choice == "溯源查询":
        page_trace()


if __name__ == "__main__":
    main()
