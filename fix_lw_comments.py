"""Give LessWrong / EA Forum / Alignment Forum comment & quick-take bookmarks in Raindrop useful titles.

Raindrop saves `...shortform-feed?commentId=X` as "Eli's shortform feed — LessWrong", so every quick take
looks the same. This looks up each comment via the forum's GraphQL API and rewrites the title/excerpt:

    Eli Tyre (quick take): Some questions that I have about AI and the overall strategic situation…
    maxnadeau on "the case for CoT unfaithfulness is overstated": Edit: Let me know if…

Idempotent: only items whose title differs from the computed one are updated.
Usage: python fix_lw_comments.py [--dry-run]
"""

import os
import re
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import requests

API_BASE = "https://api.raindrop.io/rest/v1"
FORUMS = {
    "lesswrong.com": "https://www.lesswrong.com/graphql",
    "alignmentforum.org": "https://www.alignmentforum.org/graphql",
    "forum.effectivealtruism.org": "https://forum.effectivealtruism.org/graphql",
}
QUERY = """query($id: String) { comment(input: {selector: {_id: $id}}) { result {
  shortform contents { plaintextMainText } user { displayName } post { title } } } }"""
TITLE_CHARS = 90
EXCERPT_CHARS = 400


def forum_api(link: str):
    host = urlparse(link).hostname or ""
    for domain, api in FORUMS.items():
        if host == domain or host.endswith("." + domain):
            return api
    return None


def comment_id(link: str):
    q = parse_qs(urlparse(link).query)
    if "commentId" in q:
        return q["commentId"][0]
    m = re.search(r"/comment/([A-Za-z0-9]{17})", link)  # /posts/<id>/<slug>/comment/<id> style
    return m.group(1) if m else None


def first_line(text: str, n: int) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= n else text[: n - 1].rsplit(" ", 1)[0] + "…"


def build(c: dict) -> tuple[str, str]:
    text = (c.get("contents") or {}).get("plaintextMainText") or ""
    author = (c.get("user") or {}).get("displayName") or "Unknown"
    post = (c.get("post") or {}).get("title") or ""
    prefix = f"{author} (quick take)" if c.get("shortform") else f'{author} on "{post}"'
    return f"{prefix}: {first_line(text, TITLE_CHARS)}", first_line(text, EXCERPT_CHARS)


def fetch_candidates(headers: dict) -> list[dict]:
    items, page = [], 0
    while True:
        r = requests.get(f"{API_BASE}/raindrops/0", headers=headers, timeout=30,
                         params={"search": "commentId", "perpage": 50, "page": page})
        r.raise_for_status()
        batch = r.json().get("items", [])
        items += batch
        if len(batch) < 50:
            break
        page += 1
    return items


def main(dry_run: bool) -> None:
    env = Path(__file__).parent / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, _, v = line.partition("=")
                os.environ.setdefault(k.strip(), v.strip().strip("'\""))
    token = os.environ.get("RAINDROP_ACCESS_TOKEN")
    if not token:
        raise SystemExit("RAINDROP_ACCESS_TOKEN not set")
    headers = {"Authorization": f"Bearer {token}"}

    fixed = 0
    for rd in fetch_candidates(headers):
        link = rd.get("link", "")
        api, cid = forum_api(link), comment_id(link)
        if not (api and cid):
            continue
        try:
            r = requests.post(api, json={"query": QUERY, "variables": {"id": cid}}, timeout=30,
                              headers={"User-Agent": "raindrop-comment-titler"})
            c = ((r.json().get("data") or {}).get("comment") or {}).get("result")
        except (requests.RequestException, ValueError) as e:
            print(f"  ! {link}: {e}")
            continue
        if not c:
            print(f"  ! comment not found: {link}")
            continue
        title, excerpt = build(c)
        if rd.get("title") == title:
            continue
        print(f"{rd.get('title')!r}\n  -> {title!r}")
        if not dry_run:
            requests.put(f"{API_BASE}/raindrop/{rd['_id']}", headers=headers, timeout=30,
                         json={"title": title, "excerpt": excerpt}).raise_for_status()
        fixed += 1
    print(f"{'Would update' if dry_run else 'Updated'} {fixed} bookmark(s).")


if __name__ == "__main__":
    main("--dry-run" in sys.argv)
