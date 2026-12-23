"""SEO audit + content generation by voice (v2.0.8).

Pure-stdlib HTML analysis (no bs4 dependency): title, meta description,
headings, images/alt, links, canonical, viewport, Open Graph, word count,
response time/size hints. Content/blog/keyword/social generation uses the
local Ollama model; files land in Documents/JARVIS Content as markdown.
Nothing is published anywhere — saving locally only (publishing = confirm).
"""
from __future__ import annotations

import os
import re
import time
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse


def documents_dir() -> Path:
    override = os.environ.get("JARVIS_DOCUMENTS_DIR")
    if override:
        return Path(override)
    return Path.home() / "Documents"


def save_content(kind: str, title: str, body: str,
                 base: Path | None = None) -> Path:
    folder = (base or documents_dir()) / "JARVIS Content"
    folder.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9 _-]", "", title).strip()[:70] or kind
    stamp = datetime.now().strftime("%Y-%m-%d %H%M")
    path = folder / f"{stamp} {safe}.md"
    path.write_text(body if body.endswith("\n") else body + "\n",
                    encoding="utf-8")
    return path


class _Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title = ""
        self._in_title = False
        self.meta: dict[str, str] = {}
        self.headings: dict[str, list[str]] = {f"h{i}": [] for i in range(1, 7)}
        self._heading: str | None = None
        self._heading_buf: list[str] = []
        self.images = 0
        self.images_no_alt = 0
        self.links_internal = 0
        self.links_external = 0
        self.canonical = ""
        self.lang = ""
        self.text_parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "html":
            self.lang = a.get("lang", "")
        elif tag == "title":
            self._in_title = True
        elif tag == "meta":
            key = (a.get("name") or a.get("property") or "").lower()
            if key:
                self.meta[key] = a.get("content", "")
        elif tag == "link" and a.get("rel", "").lower() == "canonical":
            self.canonical = a.get("href", "")
        elif tag in self.headings:
            self._heading, self._heading_buf = tag, []
        elif tag == "img":
            self.images += 1
            if not a.get("alt", "").strip():
                self.images_no_alt += 1
        elif tag == "a" and a.get("href"):
            href = a["href"].strip()
            if href.startswith(("http://", "https://")):
                self.links_external += 1
            elif not href.startswith(("#", "mailto:", "tel:", "javascript:")):
                self.links_internal += 1
        elif tag in ("script", "style", "noscript"):
            self._skip += 1

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        elif tag == self._heading:
            text = " ".join("".join(self._heading_buf).split())
            if text:
                self.headings[tag].append(text)
            self._heading = None
        elif tag in ("script", "style", "noscript") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        if self._heading:
            self._heading_buf.append(data)
        if not self._skip and data.strip():
            self.text_parts.append(data.strip())


def analyze_html(html: str, url: str, elapsed_s: float | None = None,
                 status: int = 200) -> dict:
    """Score + findings. Pure function — unit-tested on fixture HTML."""
    page = _Page()
    try:
        page.feed(html or "")
    except Exception:  # noqa: BLE001 - malformed HTML still gets a report
        pass
    title = " ".join(page.title.split())
    desc = page.meta.get("description", "").strip()
    words = len(" ".join(page.text_parts).split())
    size_kb = round(len((html or "").encode("utf-8", "ignore")) / 1024)
    checks: list[dict] = []

    def check(name, ok, detail, fix=""):
        checks.append({"name": name, "ok": bool(ok), "detail": detail,
                       "fix": fix})

    check("HTTPS", url.lower().startswith("https://"), url,
          "Serve the site over HTTPS — Google ranks it higher and browsers warn without it.")
    check("Title tag", 10 <= len(title) <= 65,
          f'"{title}" ({len(title)} chars)' if title else "missing",
          "Write a unique 30-60 character title with the main keyword first.")
    check("Meta description", 70 <= len(desc) <= 165,
          f"{len(desc)} chars" if desc else "missing",
          "Add a 120-160 character description with keyword + call to action (e.g. WhatsApp number).")
    h1 = page.headings["h1"]
    check("Single H1", len(h1) == 1,
          f"{len(h1)} found" + (f': "{h1[0]}"' if h1 else ""),
          "Use exactly one H1 containing the page's main keyword.")
    check("Subheadings (H2)", len(page.headings["h2"]) >= 2,
          f"{len(page.headings['h2'])} H2 headings",
          "Break content with H2 subheadings containing related keywords.")
    check("Content length", words >= 300, f"~{words} words",
          "Aim for 600+ helpful words on important pages.")
    check("Image alt text", page.images == 0 or page.images_no_alt == 0,
          f"{page.images} images, {page.images_no_alt} missing alt",
          "Give every image descriptive alt text with keywords where natural.")
    check("Internal links", page.links_internal >= 3,
          f"{page.links_internal} internal, {page.links_external} external",
          "Link to your course/contact pages from every page.")
    check("Canonical URL", bool(page.canonical),
          page.canonical or "missing",
          "Add a canonical link tag to avoid duplicate-content issues.")
    check("Mobile viewport", "viewport" in page.meta,
          page.meta.get("viewport", "missing"),
          "Add the viewport meta tag — most students visit on phones.")
    check("Open Graph tags", "og:title" in page.meta,
          "present" if "og:title" in page.meta else "missing",
          "Add og:title/og:description/og:image so WhatsApp/Facebook shares look professional.")
    check("Page language", bool(page.lang), page.lang or "missing",
          'Set <html lang="en">.')
    if elapsed_s is not None:
        check("Response time", elapsed_s < 2.0, f"{elapsed_s:.1f}s",
              "Slow server response hurts rankings — check hosting/caching.")
    check("HTML size", size_kb < 500, f"{size_kb} KB",
          "Very large HTML slows loading; minify and lazy-load.")
    passed = sum(1 for c in checks if c["ok"])
    score = round(100 * passed / len(checks)) if checks else 0
    return {"url": url, "status": status, "score": score, "title": title,
            "description": desc, "words": words, "size_kb": size_kb,
            "elapsed_s": elapsed_s, "checks": checks,
            "headings": page.headings,
            "issues": [c for c in checks if not c["ok"]]}


def audit_markdown(report: dict) -> str:
    lines = [f"# SEO Audit — {report['url']}",
             f"\n**Score: {report['score']}/100** · HTTP {report['status']} · "
             f"~{report['words']} words · {report['size_kb']} KB"
             + (f" · {report['elapsed_s']:.1f}s response"
                if report.get("elapsed_s") is not None else ""),
             f"\nTitle: {report['title'] or '(missing)'}",
             f"\nMeta description: {report['description'] or '(missing)'}",
             "\n## Checks\n"]
    for c in report["checks"]:
        lines.append(f"- {'✅' if c['ok'] else '❌'} **{c['name']}** — {c['detail']}"
                     + (f"\n  Fix: {c['fix']}" if not c["ok"] and c["fix"] else ""))
    lines.append("\n## Top priorities\n")
    for i, c in enumerate(report["issues"][:5], 1):
        lines.append(f"{i}. **{c['name']}**: {c['fix']}")
    if not report["issues"]:
        lines.append("No issues found in this basic audit. Next level: "
                     "Search Console queries, backlinks, and content depth.")
    lines.append("\n_Generated by JARVIS. Basic on-page audit only — not a "
                 "replacement for Search Console data._")
    return "\n".join(lines)


def normalize_url(raw: str) -> str:
    u = (raw or "").strip().strip(" .,!?\"'")
    u = re.sub(r"\s+dot\s+", ".", u, flags=re.I)
    u = re.sub(r"^(the\s+)?(website|site|url)\s+", "", u, flags=re.I)
    if not re.match(r"https?://", u, re.I):
        u = "https://" + u
    return u


async def fetch_and_audit(raw_url: str) -> dict:
    url = normalize_url(raw_url)
    host = urlparse(url).hostname or ""
    if not host or "." not in host:
        return {"success": False,
                "reason": f"'{raw_url}' doesn't look like a website address, Sir. "
                          "Try 'SEO audit hajverycollege.com'."}
    try:
        import httpx
        started = time.monotonic()
        async with httpx.AsyncClient(timeout=20.0, trust_env=False,
                                     follow_redirects=True,
                                     headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) JARVIS"}) as client:
            resp = await client.get(url)
        elapsed = time.monotonic() - started
        report = analyze_html(resp.text, str(resp.url), elapsed, resp.status_code)
        report["success"] = True
        return report
    except Exception as exc:  # noqa: BLE001
        return {"success": False,
                "reason": f"I couldn't fetch {url} ({type(exc).__name__}), Sir. "
                          "Check the address and your internet, then try again."}


CONTENT_PROMPTS = {
    "blog": ("Write a complete, SEO-friendly blog post in markdown: H1 title, "
             "meta description line, intro hook, H2/H3 sections, practical "
             "examples for students in Lahore, Pakistan, FAQ section, and a "
             "call to action to WhatsApp for admission. Natural keyword use, "
             "no stuffing. 700-1000 words."),
    "article": ("Write a clear, helpful article in markdown with headings and "
                "practical examples. 500-800 words."),
    "social": ("Write 3 ready-to-post social media captions (Facebook/Instagram/"
               "WhatsApp status style) with emojis kept professional, hashtags, "
               "and a WhatsApp call to action."),
    "ad": ("Write 3 short ad copies: headline, 2-line body, call to action. "
           "Punchy, honest, no false claims."),
    "keywords": ("Give keyword ideas grouped by intent: main keywords, long-tail "
                 "keywords, question keywords (what/how/best), and local "
                 "keywords with Lahore/Pakistan. Table format with search "
                 "intent and a suggested page/blog title for each group."),
    "seo_meta": ("Write 3 options each: SEO title (under 60 chars), meta "
                 "description (under 160 chars), and URL slug. Keyword first."),
    "script": ("Write a short YouTube video script: hook (first 10 seconds), "
               "main points with timestamps, examples, and outro call to action."),
}


async def generate_content(ollama, kind: str, topic: str,
                           context: str = "") -> dict:
    status = await ollama.status()
    if not (status.get("available") and status.get("model_present")):
        return {"success": False,
                "reason": "Content writing needs my AI model, Sir — open "
                          "Settings, AI and download the model first (one time)."}
    system = ("You are J.A.R.V.I.S. writing for Adnan, a professor in Lahore "
              "who runs Hajvery Skills Institute (hajverycollege.com) and the "
              "ClickLytics YouTube channel. Simple, professional English. "
              + CONTENT_PROMPTS.get(kind, CONTENT_PROMPTS["article"]))
    user = f"Topic: {topic}" + (f"\nContext: {context}" if context else "")
    ai = await ollama.chat(
        [{"role": "system", "content": system},
         {"role": "user", "content": user}],
        num_predict=1100, num_ctx=4096, temperature=0.7)
    if not ai.get("success") or not ai.get("reply"):
        return {"success": False,
                "reason": ai.get("error") or "The AI model didn't produce content, Sir."}
    return {"success": True, "body": ai["reply"]}
