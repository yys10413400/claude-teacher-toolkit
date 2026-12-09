"""GitHub에서 최근 새로 뜨는 Claude 스킬·MCP 저장소를 찾아 trending.json 으로 저장합니다.

GitHub Actions(.github/workflows/trending.yml)가 매주 자동으로 실행해요.
직접 실행: python scripts/update_trending.py   (GITHUB_TOKEN 이 있으면 더 넉넉하게 검색돼요)
"""
import json
import os
import re
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "trending.json"
DAYS = 180        # 최근 이 기간 안에 만들어진 저장소만
MIN_STARS = 100   # 별이 이보다 적으면 빼요
PER_KIND = 10     # 분류마다 몇 개 보여 줄지

SINCE = (datetime.now(timezone.utc) - timedelta(days=DAYS)).strftime("%Y-%m-%d")
QUERIES = {
    "스킬": [
        f"topic:claude-skills created:>{SINCE}",
        f"topic:agent-skills created:>{SINCE}",
        f"topic:claude-code created:>{SINCE}",
        f"claude skills in:name,description created:>{SINCE}",
    ],
    "MCP": [
        f"topic:mcp-server created:>{SINCE}",
        f"topic:mcp created:>{SINCE}",
    ],
}


# 이름·설명에 이 말이 있어야 그 분류로 넣어요.
MUST = {
    "스킬": [re.compile(r"\bskills?\b", re.I), re.compile(r"claude|agent|codex", re.I)],
    "MCP": [re.compile(r"\bmcp\b|model context protocol", re.I)],
}
# 선생님께 맞지 않는 주제는 빼요.
BLOCK = re.compile(r"pentest|penetration|exploit|jailbreak|hack|crack|bypass|crypto|trading|casino|nsfw|adult|"
                   r"proxy|vpn|scrap|steal|pool every plan|reverse.?engineer", re.I)


def relevant(kind, it):
    # 분류 판단은 이름과 설명만 봐요. (주제 태그는 아무나 붙일 수 있어서 빼요)
    text = f"{it['full_name']} {it.get('description') or ''}"
    return all(p.search(text) for p in MUST[kind]) and not BLOCK.search(text)


def api(url):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "claude-teacher-toolkit"}
    if os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as r:
        return json.load(r)


def search(q):
    url = "https://api.github.com/search/repositories?" + urllib.parse.urlencode(
        {"q": f"{q} stars:>={MIN_STARS} fork:false archived:false", "sort": "stars", "order": "desc", "per_page": 100})
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "claude-teacher-toolkit"}
    if os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as r:
        return json.load(r)["items"]


def main():
    # 페이지에 이미 한국어 설명과 함께 들어 있는 추천 저장소는 빼요.
    html = (ROOT / "index.html").read_text(encoding="utf-8")
    curated = {r.lower() for r in re.findall(r'repo: "([^"]+)"', html)}

    seen, result = set(curated), {}
    for kind, queries in QUERIES.items():
        found = []
        for q in queries:
            try:
                found += search(q)
            except Exception as e:  # 검색 하나가 실패해도 나머지는 계속
                print("검색 실패:", q, e)
        found.sort(key=lambda x: x["stargazers_count"], reverse=True)
        picks = []
        for it in found:
            name = it["full_name"]
            if name.lower() in seen or not relevant(kind, it):
                continue
            seen.add(name.lower())
            picks.append({
                "repo": name,
                "desc": (it.get("description") or "").strip()[:200],
                "stars": it["stargazers_count"],
                "created": it["created_at"][:10],
            })
            if len(picks) >= PER_KIND:
                break
        result[kind] = picks

    if not any(result.values()):
        raise SystemExit("하나도 찾지 못해서 trending.json 을 바꾸지 않았어요.")
    # 한국어 설명이 붙은 추천 저장소의 별 개수도 같이 저장해요. (페이지가 GitHub에 직접 묻지 않아도 되게)
    stars = {}
    for repo in re.findall(r'repo: "([^"]+)"', html):
        try:
            stars[repo] = api("https://api.github.com/repos/" + repo)["stargazers_count"]
        except Exception as e:
            print("별 개수 못 가져옴:", repo, e)
    data = {"updated": datetime.now(timezone.utc).strftime("%Y-%m-%d"), "days": DAYS, "stars": stars, "items": result}
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print({k: len(v) for k, v in result.items()})


if __name__ == "__main__":
    main()
