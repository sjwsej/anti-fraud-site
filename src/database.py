"""SQLite 数据层：资讯 / 题目 / 日志 / 抓取状态 四张表。

设计要点（对应修正后计划书）：
- 来源(source)动态标注，不再写死"国家反诈中心"
- 每篇资讯带 content_hash 用于溯源校验
- 题目与资讯强关联(news_id)
- 抓取状态按源独立，支持失败隔离与健康监控
"""
import sqlite3
import os
import json
import datetime

DB_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "antifraud.db"
)


def get_conn():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_conn()
    c = conn.cursor()
    c.executescript(
        """
        CREATE TABLE IF NOT EXISTS news (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source TEXT,
            source_label TEXT,
            title TEXT,
            publish_time TEXT,
            url TEXT UNIQUE,
            content TEXT,
            raw_snapshot TEXT,
            content_hash TEXT,
            fetched_at TEXT,
            has_questions INTEGER DEFAULT 0,
            archived INTEGER DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS questions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            news_id INTEGER,
            stem TEXT,
            answer TEXT,
            rationale TEXT,
            source_paragraph TEXT,
            generated_at TEXT,
            validated INTEGER DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            time TEXT,
            level TEXT,
            source TEXT,
            message TEXT,
            url TEXT
        );
        CREATE TABLE IF NOT EXISTS crawl_state (
            source TEXT PRIMARY KEY,
            last_fetch_time TEXT,
            last_fetched_count INTEGER DEFAULT 0,
            health_status TEXT,
            last_error TEXT
        );
        """
    )
    conn.commit()
    conn.close()
    _migrate()


def _migrate():
    """增量迁移：为 questions 表补充新题型字段（幂等，可重复执行）。"""
    conn = get_conn()
    c = conn.cursor()
    cols = [r[1] for r in c.execute("PRAGMA table_info(questions)")]
    if "q_type" not in cols:
        c.execute("ALTER TABLE questions ADD COLUMN q_type TEXT DEFAULT 'judge'")
    if "options" not in cols:
        c.execute("ALTER TABLE questions ADD COLUMN options TEXT")
    conn.commit()
    conn.close()


def log(level, source, message, url=""):
    conn = get_conn()
    c = conn.cursor()
    c.execute(
        "INSERT INTO logs(time,level,source,message,url) VALUES(?,?,?,?,?)",
        (datetime.datetime.now().isoformat(timespec="seconds"), level, source, message, url),
    )
    conn.commit()
    conn.close()


def news_exists(url):
    conn = get_conn()
    row = conn.execute("SELECT 1 FROM news WHERE url=?", (url,)).fetchone()
    conn.close()
    return row is not None


def insert_news(source, source_label, title, publish_time, url, content, raw_snapshot, content_hash):
    conn = get_conn()
    c = conn.cursor()
    c.execute(
        """INSERT OR IGNORE INTO news
           (source, source_label, title, publish_time, url, content, raw_snapshot, content_hash, fetched_at)
           VALUES(?,?,?,?,?,?,?,?,?)""",
        (
            source,
            source_label,
            title,
            publish_time,
            url,
            content,
            raw_snapshot,
            content_hash,
            datetime.datetime.now().isoformat(timespec="seconds"),
        ),
    )
    conn.commit()
    conn.close()


def set_news_has_questions(news_id):
    conn = get_conn()
    conn.execute("UPDATE news SET has_questions=1 WHERE id=?", (news_id,))
    conn.commit()
    conn.close()


def get_news(news_id):
    conn = get_conn()
    row = conn.execute("SELECT * FROM news WHERE id=?", (news_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def get_question(qid):
    conn = get_conn()
    row = conn.execute("SELECT * FROM questions WHERE id=?", (qid,)).fetchone()
    conn.close()
    return dict(row) if row else None


def search_news(keyword="", source="", only_with_questions=False, limit=200):
    conn = get_conn()
    sql = "SELECT * FROM news WHERE 1=1"
    params = []
    if keyword:
        sql += " AND (title LIKE ? OR content LIKE ?)"
        params += [f"%{keyword}%", f"%{keyword}%"]
    if source:
        sql += " AND source=?"
        params.append(source)
    if only_with_questions:
        sql += " AND has_questions=1"
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(limit)
    rows = conn.execute(sql, params).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def insert_question(news_id, stem, answer, rationale, source_paragraph, q_type="judge", options=None, validated=0):
    conn = get_conn()
    c = conn.cursor()
    options_json = json.dumps(options, ensure_ascii=False) if options else None
    c.execute(
        """INSERT INTO questions
           (news_id, stem, answer, rationale, source_paragraph, q_type, options, generated_at, validated)
           VALUES(?,?,?,?,?,?,?,?,?)""",
        (
            news_id,
            stem,
            answer,
            rationale,
            source_paragraph,
            q_type,
            options_json,
            datetime.datetime.now().isoformat(timespec="seconds"),
            validated,
        ),
    )
    conn.commit()
    conn.close()


def get_questions_by_news(news_id):
    conn = get_conn()
    rows = conn.execute("SELECT * FROM questions WHERE news_id=?", (news_id,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def question_stem_exists(stem):
    """判断某题干是否已在题库中（跨资讯去重，避免重复出题）。"""
    conn = get_conn()
    row = conn.execute("SELECT 1 FROM questions WHERE stem=?", (stem,)).fetchone()
    conn.close()
    return row is not None


def delete_questions_by_news(news_id):
    """删除某篇资讯下的全部题目（用于强制重新生成）。"""
    conn = get_conn()
    conn.execute("UPDATE news SET has_questions=0 WHERE id=?", (news_id,))
    conn.execute("DELETE FROM questions WHERE news_id=?", (news_id,))
    conn.commit()
    conn.close()


def get_random_question_count():
    conn = get_conn()
    n = conn.execute("SELECT COUNT(*) FROM questions").fetchone()[0]
    conn.close()
    return n


def get_random_question(exclude_ids=None):
    conn = get_conn()
    sql = "SELECT q.* FROM questions q JOIN news n ON q.news_id=n.id WHERE 1=1"
    params = []
    if exclude_ids:
        placeholders = ",".join("?" * len(exclude_ids))
        sql += f" AND q.id NOT IN ({placeholders})"
        params = list(exclude_ids)
    sql += " ORDER BY RANDOM() LIMIT 1"
    row = conn.execute(sql, params).fetchone()
    conn.close()
    return dict(row) if row else None


def count_questions():
    conn = get_conn()
    n = conn.execute("SELECT COUNT(*) FROM questions").fetchone()[0]
    conn.close()
    return n


def count_news():
    conn = get_conn()
    n = conn.execute("SELECT COUNT(*) FROM news").fetchone()[0]
    conn.close()
    return n


def set_crawl_state(source, health_status, last_fetched_count=0, last_error=""):
    conn = get_conn()
    conn.execute(
        """INSERT INTO crawl_state(source, last_fetch_time, last_fetched_count, health_status, last_error)
           VALUES(?,?,?,?,?)
           ON CONFLICT(source) DO UPDATE SET
             last_fetch_time=excluded.last_fetch_time,
             last_fetched_count=excluded.last_fetched_count,
             health_status=excluded.health_status,
             last_error=excluded.last_error""",
        (
            source,
            datetime.datetime.now().isoformat(timespec="seconds"),
            last_fetched_count,
            health_status,
            last_error,
        ),
    )
    conn.commit()
    conn.close()


def get_crawl_state(source):
    conn = get_conn()
    row = conn.execute("SELECT * FROM crawl_state WHERE source=?", (source,)).fetchone()
    conn.close()
    return dict(row) if row else None


def get_all_crawl_state():
    conn = get_conn()
    rows = conn.execute("SELECT * FROM crawl_state").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_logs(limit=100):
    conn = get_conn()
    rows = conn.execute("SELECT * FROM logs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def archive_old_tips(years=1):
    """提示类资讯发布超期后归档（案例类长期保留）。返回归档条数。"""
    conn = get_conn()
    cutoff = (datetime.datetime.now() - datetime.timedelta(days=365 * years)).strftime("%Y-%m-%d")
    cur = conn.execute(
        "UPDATE news SET archived=1 WHERE source IN ('mps_jingfang','mps_media') AND publish_time<>'' AND publish_time < ? AND archived=0",
        (cutoff,),
    )
    n = cur.rowcount
    conn.commit()
    conn.close()
    return n
