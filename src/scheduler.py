"""后台定时调度：启动时自动播种（库空则先抓一轮）+ 周期增量抓取。

设计要点：
- 独立守护线程，不阻塞 Streamlit 前端；
- 启动即检查：若库为空，先抓一轮填满，保证任何设备打开都有内容；
- 按配置周期（默认 24h）增量抓取新官方资讯，可选自动生成题库；
- 单例：多次调用 start_scheduler 不会重复起线程（Streamlit 每次交互都会重跑脚本）。
"""
import threading
import time
import datetime

import src.database as db
import src.crawler as crawler
import src.quizgen as quizgen

_thread = None
_interval = 24 * 3600
_state = {
    "running": False,
    "last_run": None,
    "next_run": None,
    "last_news": None,
    "last_questions": None,
    "last_error": None,
}


def _run_crawl(cfg_path, interval, gen_questions, reason):
    global _state
    try:
        n = crawler.run_all(cfg_path)
        _state["last_news"] = n
        if gen_questions:
            try:
                q = quizgen.generate_for_all(cfg_path)
                _state["last_questions"] = q
            except Exception as e:
                db.log("ERROR", "SCHEDULER", f"自动生成题目失败：{e}")
        _state["last_error"] = None
        db.log("INFO", "SCHEDULER", f"{reason} 抓取完成，新增 {n} 条")
    except Exception as e:
        _state["last_error"] = str(e)
        db.log("ERROR", "SCHEDULER", f"{reason} 抓取异常：{e}")
    finally:
        now = datetime.datetime.now()
        _state["last_run"] = now
        _state["next_run"] = now + datetime.timedelta(seconds=interval)


def _loop(cfg_path, interval, seed_if_empty, gen_questions):
    global _state
    _state["running"] = True
    if seed_if_empty and db.count_news() == 0:
        db.log("INFO", "SCHEDULER", "库为空，执行首次自动播种抓取")
        _run_crawl(cfg_path, interval, gen_questions, "seed")
    while _state["running"]:
        time.sleep(interval)
        if not _state["running"]:
            break
        _run_crawl(cfg_path, interval, gen_questions, "scheduled")


def start_scheduler(cfg_path):
    """启动调度线程（单例）。已在跑则直接返回。"""
    global _thread, _interval
    cfg = crawler.load_config(cfg_path)
    scfg = cfg.get("scheduler", {})
    if not scfg.get("enabled", True):
        return
    if _thread is not None and _thread.is_alive():
        return
    interval = int(scfg.get("interval_hours", 24)) * 3600
    seed = scfg.get("seed_if_empty", True)
    gen_q = scfg.get("auto_generate_questions", True)
    _interval = interval
    _thread = threading.Thread(
        target=_loop, args=(cfg_path, interval, seed, gen_q), daemon=True
    )
    _thread.start()


def stop_scheduler():
    global _state
    _state["running"] = False


def get_status():
    """返回当前调度状态字典。"""
    return dict(_state)


def is_running():
    return _thread is not None and _thread.is_alive()


def get_scheduler_cfg(cfg_path):
    """返回 scheduler 配置块（供前端展示当前设置）。"""
    try:
        cfg = crawler.load_config(cfg_path)
        return cfg.get("scheduler", {})
    except Exception:
        return {}
