"""
Coding-question sources.

- LeetCode:      public (unofficial) GraphQL endpoint, filtered by topic tag + difficulty. Paid-only problems skipped.
- Codewars:      official API v1 (code-challenges/{slug}). It has no search, so Gemini proposes kata slugs and
                 each one is verified here; anything that 404s is dropped.
- Techie Delight: no API. Gemini proposes article slugs, we fetch the page to verify it exists and read its title.

Only titles, metadata and links are shown in the app (not the full problem statements).
"""
import random
import re
from functools import lru_cache

import requests

UA = {"User-Agent": "Mozilla/5.0 (InterviewAssistant)"}
TIMEOUT = 10

LC_QUERY = """
query list($categorySlug: String, $limit: Int, $skip: Int, $filters: QuestionListFilterInput) {
  questionList(categorySlug: $categorySlug, limit: $limit, skip: $skip, filters: $filters) {
    totalNum
    data { title titleSlug difficulty acRate isPaidOnly topicTags { name slug } }
  }
}"""


def _lc_page(tag, difficulty, limit, skip):
    r = requests.post(
        "https://leetcode.com/graphql",
        json={"query": LC_QUERY, "variables": {
            "categorySlug": "", "limit": limit, "skip": skip,
            "filters": {"tags": [tag], "difficulty": difficulty.upper()}}},
        headers={**UA, "Referer": "https://leetcode.com/problemset/", "Content-Type": "application/json"},
        timeout=TIMEOUT,
    )
    r.raise_for_status()
    return r.json()["data"]["questionList"]


def leetcode(tag, difficulty="MEDIUM", count=2, why=""):
    try:
        total = _lc_page(tag, difficulty, 1, 0)["totalNum"]
        skip = random.randint(0, max(0, total - 40))  # vary picks between interviews
        data = _lc_page(tag, difficulty, 40, skip)["data"]
        free = [q for q in data if not q["isPaidOnly"]]
        picks = random.sample(free, min(count, len(free)))
        return [{
            "source": "LeetCode", "title": q["title"], "difficulty": q["difficulty"],
            "url": f"https://leetcode.com/problems/{q['titleSlug']}/",
            "tags": [t["name"] for t in q["topicTags"]][:5],
            "meta": f"acceptance {q['acRate']:.0f}%", "why": why,
        } for q in picks]
    except Exception as e:  # endpoint is unofficial; degrade to a tag link instead of failing the round
        return [{
            "source": "LeetCode", "title": f"{tag} problems ({difficulty.lower()})", "difficulty": difficulty.title(),
            "url": f"https://leetcode.com/tag/{tag}/", "tags": [tag], "meta": f"live lookup failed: {type(e).__name__}",
            "why": why,
        }]


@lru_cache(maxsize=512)
def codewars(slug, why=""):
    slug = slug.strip().strip("/").split("/")[-1]
    try:
        r = requests.get(f"https://www.codewars.com/api/v1/code-challenges/{slug}", headers=UA, timeout=TIMEOUT)
        if r.status_code != 200:
            return None
        k = r.json()
        return {
            "source": "Codewars", "title": k.get("name"), "difficulty": (k.get("rank") or {}).get("name") or "beta",
            "url": k.get("url") or f"https://www.codewars.com/kata/{slug}",
            "tags": (k.get("tags") or [])[:5],
            "meta": ", ".join((k.get("languages") or [])[:6]), "why": why,
        }
    except requests.RequestException:
        return None


@lru_cache(maxsize=512)
def techiedelight(slug, why=""):
    slug = slug.strip().strip("/").split("/")[-1]
    url = f"https://www.techiedelight.com/{slug}/"
    try:
        r = requests.get(url, headers=UA, timeout=TIMEOUT, allow_redirects=True)
        if r.status_code != 200:
            return None
        m = re.search(r"<title>(.*?)</title>", r.text, re.S | re.I)
        title = re.sub(r"\s*[|–-]\s*Techie Delight.*$", "", (m.group(1) if m else slug)).strip()
        if not title or "page not found" in title.lower():
            return None
        return {"source": "Techie Delight", "title": title, "difficulty": "", "url": r.url, "tags": [], "meta": "", "why": why}
    except requests.RequestException:
        return None


def build_coding_round(plan, per_topic=2):
    out = []
    for t in plan.get("leetcode_topics", []):
        out += leetcode(t["tag_slug"], t["difficulty"], per_topic, t.get("why", ""))
    for k in plan.get("codewars_katas", []):
        item = codewars(k["slug"], k.get("why", ""))
        if item:
            out.append(item)
    for p in plan.get("techiedelight_problems", []):
        item = techiedelight(p["slug"], p.get("why", ""))
        if item:
            out.append(item)
    return out
