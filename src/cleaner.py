"""HTML 清洗与个人信息脱敏。

对应修正后计划书 4.2.1 / 新增合规点：
- 编码自动探测(政府老站可能为 GBK)
- 正文多选择器抽取 + 兜底(取正文最长 div)
- 空白/换行归一
- 个人数据脱敏：手机 / 身份证 / 银行卡 / 邮箱 / QQ，避免案例库泄露当事人隐私
"""
import re
import chardet
from bs4 import BeautifulSoup

PHONE_RE = re.compile(r"1[3-9]\d{9}")
ID_RE = re.compile(r"\b\d{17}[\dXx]\b")
BANK_RE = re.compile(r"\b\d{16,19}\b")
EMAIL_RE = re.compile(r"[\w.]+@[\w.]+")
QQ_RE = re.compile(r"[Qq][Qq][：: ]?\s?\d{5,12}")

# 详情页正文候选选择器（按常见政府站模板排序）
CONTENT_SELECTORS = [
    "div.TRS_Editor", "div.v_news_content", "div.article",
    "div#content", "div.content", "div.newscon", "div.text", "div.pages_content",
]


def decode_html(resp):
    """根据响应头 / chardet 探测解码，失败回退 utf-8。"""
    raw = resp.content
    enc = resp.encoding
    if not enc or enc.lower() == "iso-8859-1":
        det = chardet.detect(raw)
        enc = det.get("encoding") or "utf-8"
    try:
        return raw.decode(enc, errors="replace")
    except (LookupError, TypeError):
        return raw.decode("utf-8", errors="replace")


def mask_pii(text):
    text = PHONE_RE.sub("1XX-XXXX-XXXX", text)
    text = ID_RE.sub("[身份证号已脱敏]", text)
    text = BANK_RE.sub("[银行卡号已脱敏]", text)
    text = EMAIL_RE.sub("[邮箱已脱敏]", text)
    text = QQ_RE.sub("QQ:[已脱敏]", text)
    return text


def extract_main_text(html):
    """抽取正文：先尝试候选选择器，再兜底取文本最长的 div。"""
    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style", "nav", "footer", "header", "iframe", "form", "noscript"]):
        tag.extract()

    for sel in CONTENT_SELECTORS:
        node = soup.select_one(sel)
        if node and len(node.get_text(strip=True)) > 200:
            return node.get_text(separator="\n", strip=True)

    best, best_len = None, 0
    for div in soup.find_all("div"):
        t = div.get_text(strip=True)
        if len(t) > best_len:
            best_len, best = len(t), div
    if best:
        return best.get_text(separator="\n", strip=True)

    body = soup.body or soup
    return body.get_text(separator="\n", strip=True)


def clean_text(text):
    """归一空白、去空行、脱敏。"""
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in text.split("\n")]
    lines = [ln for ln in lines if ln]
    text = "\n".join(lines)
    return mask_pii(text)


def clean_html(resp):
    """一步到位：解码 -> 抽正文 -> 清洗。返回 (正文, 原始快照)。"""
    html = decode_html(resp)
    text = clean_text(extract_main_text(html))
    return text, html


def parse_date(text):
    """从文本中抽取 YYYY-MM-DD 风格日期。"""
    m = re.search(r"(\d{4})[-年./](\d{1,2})[-月./](\d{1,2})", text)
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    return ""
