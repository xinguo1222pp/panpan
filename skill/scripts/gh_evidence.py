#!/usr/bin/env python3
"""Collect objective GitHub evidence for a week of a month, so Claude can score code-related goals.

Usage: python gh_evidence.py --repo owner/name --month 2026-10 --week 2 [--author login]
Optional: export GITHUB_TOKEN=... (raises rate limit; needed for private repos)
Outputs JSON: commit count, sample commit messages, merged PR count, closed issue count.
"""
import argparse, json, os, sys, urllib.parse, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import panpan as pp


def get(url):
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "panpan"})
    tok = os.environ.get("GITHUB_TOKEN")
    if tok:
        req.add_header("Authorization", f"Bearer {tok}")
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True); ap.add_argument("--month", required=True)
    ap.add_argument("--week", type=int, required=True); ap.add_argument("--author")
    a = ap.parse_args()
    s, e = pp.week_range(a.month, a.week)
    start, end = f"{a.month}-{s:02d}", f"{a.month}-{e:02d}"
    q = {"since": start + "T00:00:00Z", "until": end + "T23:59:59Z", "per_page": 100}
    if a.author:
        q["author"] = a.author
    try:
        commits = get(f"https://api.github.com/repos/{a.repo}/commits?" + urllib.parse.urlencode(q))
        prs = get("https://api.github.com/search/issues?" + urllib.parse.urlencode(
            {"q": f"repo:{a.repo} is:pr is:merged merged:{start}..{end}" + (f" author:{a.author}" if a.author else "")}))
        issues = get("https://api.github.com/search/issues?" + urllib.parse.urlencode(
            {"q": f"repo:{a.repo} is:issue is:closed closed:{start}..{end}"}))
    except Exception as ex:
        pp.die(f"GitHub API 请求失败：{ex}", hint="私有仓库或限流时设置 GITHUB_TOKEN；或让用户手动贴出提交记录")
    pp.out({"repo": a.repo, "range": [start, end], "commits": len(commits),
            "commit_messages": [c["commit"]["message"].splitlines()[0] for c in commits[:15]],
            "merged_prs": prs.get("total_count"), "closed_issues": issues.get("total_count"),
            "note": "commits 最多统计100条；这些是证据，不是分数，请对照验收标准自己判断"})


if __name__ == "__main__":
    main()
