import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import src.crawler as crawler
import src.database as db
import src.quizgen as quizgen
import src.exporter as ex

cfg = crawler.load_config("config/sources.yaml")
# 仅验证 SPP 源；临时放宽关键词以捕获真实政府文章，证明端到端管线
spp = [s for s in cfg["sources"] if s["key"] == "spp_cases"][0]
spp = dict(spp)
spp["keywords"] = []  # 验证时不过滤，生产配置保留电诈关键词
spp["max_pages_per_source"] = 1
spp["max_items_per_source"] = 2

print("[1] 抓取 SPP 源（真实列表页）...")
n = crawler.crawl_source(spp, cfg["crawler"])
print("    本轮新增:", n, "| DB 总数:", db.count_news())

rows = db.search_news(limit=5)
print("[2] 已入库资讯示例:")
for r in rows:
    print("   -", r["source_label"], "|", r["title"][:46], "| 正文长度", len(r["content"]))

if rows:
    print("[3] 为全部资讯生成情景题（规则生成，无 AI）...")
    total_q = quizgen.generate_for_all("config/sources.yaml", force=True)
    print("    本轮生成题目总数:", total_q, "| DB 题目总数:", db.count_questions())

    nid = rows[0]["id"]
    qs = db.get_questions_by_news(nid)
    print("    首条资讯题目示例:")
    for q in qs[:3]:
        print("    题型:", q["q_type"], "| 题干:", q["stem"][:50], "| 答案:", q["answer"])
        if q["options"]:
            print("      选项:", q["options"])

    print("[4] 导出 TXT + Word ...")
    txt = ex.export_txt(nid)
    docx_path = ex.export_docx(nid)
    print("    TXT 长度:", len(txt), "| Word 文件:", docx_path,
          "| 存在:", os.path.exists(docx_path))
    print("[5] 内容哈希(溯源):", db.get_news(nid)["content_hash"][:24], "...")

print("VERIFY_DONE")
