"""溯源导出模块。

对应修正后计划书 4.5：导出固定四模块
  ① 完整官方资讯原文(零修改) ② 标准来源标注 ③ 对应 AI 判断题题库 ④ 每题答案与解析
并附带内容哈希，供溯源查询页复算比对（可核验、防篡改）。
支持 TXT 与 Word(.docx)。
"""
import os
import html as _html

import src.database as db

OUT_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "exports"
)


def build_blocks(news_id):
    news = db.get_news(news_id)
    if not news:
        return None
    questions = db.get_questions_by_news(news_id)

    src_block = (
        f"来源标注：{news['source_label']}\n"
        f"发布时间：{news['publish_time'] or '未知'}\n"
        f"官方原文链接：{news['url']}\n"
        f"本地内容哈希(SHA256)：{news['content_hash']}\n"
        f"抓取归档时间：{news['fetched_at']}"
    )

    quiz_block = ""
    for i, q in enumerate(questions, 1):
        quiz_block += (
            f"\n第 {i} 题（判断题）\n"
            f"题干：{q['stem']}\n"
            f"标准答案：{q['answer']}\n"
            f"AI 解析：{q['rationale']}\n"
            f"原文依据：{q['source_paragraph']}\n"
        )
    if not quiz_block:
        quiz_block = "\n（本篇暂未生成题目）\n"

    blocks = {
        "title": news["title"],
        "source": src_block,
        "original": news["content"],
        "quiz": quiz_block,
        "hash": news["content_hash"],
    }
    return blocks


def to_text(blocks):
    return (
        f"【反诈学习资料·官方溯源】\n\n"
        f"标题：{blocks['title']}\n\n"
        f"========== ② 来源标注 ==========\n{blocks['source']}\n\n"
        f"========== ① 官方原文（零修改） ==========\n{blocks['original']}\n\n"
        f"========== ③④ 题库与解析 =========={blocks['quiz']}\n"
        f"----------------------------------------\n"
        f"使用提示：本资料仅限内部公益反诈学习，禁止公开传播、禁止商用牟利。\n"
        f"国家反诈中心 / 公安部 / 最高检 不会通过私聊要求转账或索要验证码。\n"
    )


def export_txt(news_id):
    blocks = build_blocks(news_id)
    if not blocks:
        return None
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, f"news_{news_id}.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write(to_text(blocks))
    return path


def export_docx(news_id):
    from docx import Document

    blocks = build_blocks(news_id)
    if not blocks:
        return None
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, f"news_{news_id}.docx")
    doc = Document()
    doc.add_heading("反诈学习资料 · 官方溯源", level=1)
    doc.add_paragraph(f"标题：{blocks['title']}")
    doc.add_heading("② 来源标注", level=2)
    doc.add_paragraph(blocks["source"])
    doc.add_heading("① 官方原文（零修改）", level=2)
    doc.add_paragraph(blocks["original"])
    doc.add_heading("③④ 题库与解析", level=2)
    doc.add_paragraph(blocks["quiz"])
    doc.add_paragraph(
        "使用提示：本资料仅限内部公益反诈学习，禁止公开传播、禁止商用牟利。"
    )
    doc.save(path)
    return path


def verify_hash(news_id):
    """复算正文哈希，与库内比对，返回 (一致: bool, 库内哈希, 当前哈希)。"""
    news = db.get_news(news_id)
    if not news:
        return None
    import hashlib

    current = hashlib.sha256(news["content"].encode("utf-8")).hexdigest()
    return (current == news["content_hash"], news["content_hash"], current)
