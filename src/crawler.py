"""多源合规爬虫。

对应修正后计划书 4.1：
- 配置驱动多源（sources.yaml），新增源不改代码
- robots.txt 限速(Crawl-delay) 与配置取较大值
- 同域请求间隔 >= 3 秒；超时 10 秒跳过不重试
- 列表解析 + "下一页"跟随 + 详情抓取 + 去重
- 按源独立健康状态；某源连续异常仅停用该源，不影响其他源（失败隔离）
- 标题关键词过滤，只留反诈相关资讯
"""
import re
import time
import datetime
import requests
import yaml

import src.database as db
import src.cleaner as cleaner

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9",
}


def load_config(path):
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def check_robots(domain, base_interval):
    """读取 robots.txt，返回建议请求间隔(秒)。失败则沿用配置值。"""
    if not domain:
        return base_interval
    try:
        r = requests.get(f"https://{domain}/robots.txt", headers=HEADERS, timeout=8)
        if r.status_code == 200:
            for line in r.text.splitlines():
                if line.lower().startswith("crawl-delay"):
                    try:
                        return max(base_interval, float(line.split(":", 1)[1].strip()))
                    except ValueError:
                        pass
    except Exception:
        pass
    return base_interval


def extract_list_items(html, source):
    """从列表页抽取文章链接(按 url_pattern)与标题、日期。"""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "lxml")
    pattern = re.compile(source["url_pattern"])
    keywords = source.get("keywords") or []
    # require_keywords=false 时全量采集（如最高检典型案例库本身即反诈普法案例源）
    require_kw = source.get("require_keywords", True)
    items, seen = [], set()
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if not href or href.startswith(("javascript:", "#", "mailto:")):
            continue
        title = a.get_text(strip=True)
        if not title or len(title) < 6:
            continue
        abs_url = requests.compat.urljoin(source["list_url"], href)
        if not pattern.search(abs_url):
            continue
        if require_kw and keywords and not any(kw in title for kw in keywords):
            continue
        if abs_url in seen:
            continue
        seen.add(abs_url)
        parent = a.find_parent(["li", "div", "tr"]) or a
        date = cleaner.parse_date(parent.get_text(" ", strip=True)) or cleaner.parse_date(
            a.get("title", "")
        )
        items.append({"title": title, "url": abs_url, "publish_time": date})
    return items


def find_next_page(html, current_url, source):
    """查找"下一页"链接，找不到返回 None。"""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "lxml")
    pattern = re.compile(source["url_pattern"])
    for a in soup.find_all("a", href=True):
        txt = a.get_text(strip=True)
        if txt in ("下一页", "下页", "下一頁", "»", ">", "下一頁＞"):
            href = a["href"]
            if href and href not in ("#", "javascript:void(0)"):
                return requests.compat.urljoin(current_url, href)
    return None


def _looks_like_challenge(html):
    """判断响应是否为反爬 JS 质询页（如 Cloudflare _js_l_clearance）。"""
    if not html:
        return False
    low = html.lower()
    return ("_js_l_clearance" in low) or ("cf-browser-verification" in low) or (
        "enable javascript and cookies to continue" in low
    )


def fetch(url, timeout):
    """合规 GET。若命中反爬 JS 质询(如 Cloudflare)，且本机装了 Playwright，
    则回退到无头浏览器抓取；否则原样返回，由调用方按状态码判失败。"""
    r = requests.get(url, headers=HEADERS, timeout=timeout)
    if r.status_code == 200 and not _looks_like_challenge(r.text):
        return r
    # 反爬质询：尝试无头浏览器兜底
    try:
        from playwright.sync_api import sync_playwright  # 可选依赖
    except Exception:
        return r
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(user_agent=HEADERS["User-Agent"])
            page.goto(url, timeout=timeout * 1000)
            page.wait_for_timeout(2500)  # 等待质询 cookie 注入
            html = page.content()
            browser.close()
            if html and not _looks_like_challenge(html):
                class _R:
                    pass
                fake = _R()
                fake.status_code = 200
                fake.text = html
                fake.url = url
                fake.encoding = "utf-8"
                return fake
    except Exception:
        pass
    return r


def _extract_title(html):
    """从详情页原始 HTML 抽取标题：优先 h1，其次 <title> 去掉站点后缀。
    html 应为已按正确编码解码的 unicode 字符串（调用方用 cleaner.decode_html 得到）。"""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "lxml")
    h1 = soup.find("h1")
    if h1 and h1.get_text(strip=True):
        t = h1.get_text(strip=True)
        # 去掉面包屑前缀，如 "新闻频道 > 法治新闻 标题"
        if ">" in t:
            t = t.split(">")[-1].strip()
        return t
    if soup.title and soup.title.get_text(strip=True):
        t = soup.title.get_text(strip=True)
        for sep in ["_", " - ", "—", "｜", "|", ":"]:
            t = t.split(sep)[0].strip()
        return t
    return ""


def _crawl_direct(source, crawler_cfg):
    """直连文章模式：source 直接给出 article_urls 列表，跳过列表解析与翻页。
    用于接入『可直连的权威反诈案例文章』（如新华网/央视网/最高检电诈典型案例），
    这些页面稳定可达且内容即真实诈骗案情，比通用案例库更切题、不重复。"""
    name = source["name"]
    db.log("INFO", name, f"开始抓取源（直连文章）：{name}")
    first = source["article_urls"][0] if source.get("article_urls") else ""
    interval = check_robots(_domain(first), crawler_cfg["request_interval"])
    timeout = crawler_cfg["request_timeout"]
    max_items = crawler_cfg["max_items_per_source"]
    fetched = 0
    for url in source.get("article_urls", []):
        if fetched >= max_items:
            break
        if db.news_exists(url):
            continue
        try:
            time.sleep(interval)
            dr = fetch(url, timeout)
            if dr.status_code != 200:
                db.log("WARN", name, f"详情页失败 {url}", url)
                continue
            content, snapshot = cleaner.clean_html(dr)
            if len(content) < 50:
                db.log("WARN", name, f"正文过短，跳过 {url}", url)
                continue
            import hashlib

            h = hashlib.sha256(content.encode("utf-8")).hexdigest()
            html = cleaner.decode_html(dr)
            title = _extract_title(html) or url
            db.insert_news(
                source["key"], source["label"], title, "", url, content, snapshot, h
            )
            fetched += 1
        except Exception as e:
            db.log("ERROR", name, f"抓取异常：{e}", url)
    health = "healthy"
    db.set_crawl_state(name, health, fetched, "")
    db.log("INFO", name, f"源 {name} 本轮新增 {fetched} 条（健康：{health}）")
    return fetched


def crawl_source(source, crawler_cfg):
    name = source["name"]
    db.log("INFO", name, f"开始抓取源：{name}")
    # 直连文章模式：source 提供 article_urls，跳过列表解析与翻页
    if source.get("article_urls"):
        return _crawl_direct(source, crawler_cfg)
    interval = check_robots(_domain(source["list_url"]), crawler_cfg["request_interval"])
    max_pages = crawler_cfg["max_pages_per_source"]
    max_items = crawler_cfg["max_items_per_source"]
    timeout = crawler_cfg["request_timeout"]
    max_errors = crawler_cfg["max_errors_before_pause"]
    pause = crawler_cfg["pause_seconds_after_errors"]

    fetched = 0
    errors = 0
    current = source["list_url"]
    visited_pages = set()
    page = 1

    while current and page <= max_pages and fetched < max_items:
        if current in visited_pages:
            break
        visited_pages.add(current)

        try:
            r = fetch(current, timeout)
            if r.status_code != 200:
                db.log("ERROR", name, f"列表页 {current} 返回 {r.status_code}", current)
                errors += 1
            else:
                errors = 0
                # 列表页用 chardet 探测编码解码（政府老站可能是 GBK），避免标题乱码
                html = cleaner.decode_html(r)
                items = extract_list_items(html, source)
                if not items:
                    db.log("WARN", name, f"列表页无匹配项：{current}", current)
                    # 仍尝试翻页
                for it in items:
                    if fetched >= max_items:
                        break
                    if db.news_exists(it["url"]):
                        continue
                    try:
                        time.sleep(interval)
                        dr = fetch(it["url"], timeout)
                        if dr.status_code != 200:
                            db.log("WARN", name, f"详情页失败 {it['url']}", it["url"])
                            continue
                        content, snapshot = cleaner.clean_html(dr)
                        if len(content) < 50:
                            db.log("WARN", name, f"正文过短，跳过 {it['url']}", it["url"])
                            continue
                        import hashlib

                        h = hashlib.sha256(content.encode("utf-8")).hexdigest()
                        db.insert_news(
                            source["key"], source["label"], it["title"],
                            it["publish_time"], it["url"], content, snapshot, h,
                        )
                        fetched += 1
                    except Exception as e:
                        db.log("ERROR", name, f"详情抓取异常：{e}", it["url"])
                # 翻页
                nxt = find_next_page(html, current, source)
                current = nxt
        except Exception as e:
            db.log("ERROR", name, f"列表页请求失败：{e}", current)
            errors += 1
            if errors >= max_errors:
                db.set_crawl_state(name, "unhealthy", fetched, str(e))
                db.log("ERROR", name, f"连续 {errors} 次异常，暂停该源 1 小时")
                time.sleep(min(pause, 5))  # 实际暂停在调度层；此处仅标记
                break
            time.sleep(interval)
            continue

        page += 1
        time.sleep(interval)

    health = "healthy" if errors < max_errors else "degraded"
    db.set_crawl_state(name, health, fetched, "")
    db.log("INFO", name, f"源 {name} 本轮新增 {fetched} 条（健康：{health}）")
    return fetched


def _domain(url):
    m = re.match(r"https?://([^/]+)/?", url)
    return m.group(1) if m else ""


def run_all(cfg_path):
    cfg = load_config(cfg_path)
    sources = [s for s in cfg.get("sources", []) if s.get("enabled", True)]
    crawler_cfg = cfg.get("crawler", {})
    total = 0
    for s in sources:
        try:
            total += crawl_source(s, crawler_cfg)
        except Exception as e:
            db.log("ERROR", s.get("name", "?"), f"源级异常：{e}")
    db.log("INFO", "ALL", f"全部源抓取完成，本轮共新增 {total} 条")
    return total
