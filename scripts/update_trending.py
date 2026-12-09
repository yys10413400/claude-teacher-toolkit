"""GitHub에서 최근 새로 뜨는 Claude 스킬·MCP 저장소를 찾아 trending.json 으로 저장합니다.

GitHub Actions(.github/workflows/trending.yml)가 매주 자동으로 실행해요.
직접 실행: python scripts/update_trending.py   (GITHUB_TOKEN 이 있으면 더 넉넉하게 검색돼요)
"""
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "trending.json"
KO_CACHE = ROOT / "ko-cache.json"   # 한 번 번역한 설명은 여기 저장해 두고 다시 써요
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


def translate(todo):
    """영어 설명을 한국어로 바꿔요. 저장소 Secrets 에 ANTHROPIC_API_KEY 가 있으면 Claude API를 써요.
    키가 없거나 실패하면 빈 결과를 돌려주고, 그 저장소는 영어 설명 그대로 보여요."""
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not todo:
        return {}
    if not key:
        print("ANTHROPIC_API_KEY 가 없어서 새 저장소", len(todo), "개는 영어 설명 그대로 둘게요.")
        return {}
    prompt = (
        "다음은 GitHub 저장소 설명이에요. 한국 초·중·고 선생님이 읽기 쉽게, 각각 한국어 한 문장(60자 안팎)으로 "
        "쉽게 바꿔 줘. 전문 용어는 풀어서 쓰고, 저장소 이름은 빼고, 과장하지 마. "
        "저장소 이름을 키로, 한국어 설명을 값으로 하는 JSON 객체만 답해 줘.\n\n"
        + json.dumps(todo, ensure_ascii=False, indent=1))
    body = json.dumps({"model": "claude-haiku-5-5", "max_tokens": 4000,
                       "messages": [{"role": "user", "content": prompt}]}).encode()
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=body, headers={
        "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    raw = ""
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            raw = r.read().decode("utf-8", "replace")
        text = "".join(b.get("text", "") for b in json.loads(raw).get("content", []))
        text = text[text.find("{"): text.rfind("}") + 1]   # ```json 같은 감싸는 글자는 떼어 내요
        out = json.loads(text)
        return {k: str(v).strip() for k, v in out.items() if k in todo and str(v).strip()}
    except urllib.error.HTTPError as e:
        print("번역 실패 (영어 그대로 둘게요):", e.code, e.read().decode("utf-8", "replace")[:300])
    except Exception as e:
        print("번역 실패 (영어 그대로 둘게요):", e, raw[:300])
    return {}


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

    # 한국어 설명 붙이기: 저장해 둔 번역을 먼저 쓰고, 새 저장소만 번역해요.
    cache = json.loads(KO_CACHE.read_text(encoding="utf-8")) if KO_CACHE.exists() else {}
    todo = {p["repo"]: p["desc"] for picks in result.values() for p in picks if p["repo"] not in cache and p["desc"]}
    cache.update(translate(todo))
    for picks in result.values():
        for p in picks:
            if cache.get(p["repo"]):
                p["ko"] = cache[p["repo"]]
    KO_CACHE.write_text(json.dumps(dict(sorted(cache.items())), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("한국어 설명:", sum("ko" in p for picks in result.values() for p in picks), "/", sum(map(len, result.values())))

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
