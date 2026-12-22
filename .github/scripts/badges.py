"""Write the JSON files behind the README's download and view badges.

Run by .github/workflows/badges.yml once a day. Each file is a shields.io
"endpoint" badge (https://shields.io/badges/endpoint-badge); the workflow
saves them on the `badges` branch and the READMEs read them from there.

    python badges.py downloads OUT_DIR
    python badges.py views OUT_DIR      (needs TRAFFIC_TOKEN, see the workflow)

Only the standard library is used.
"""

import datetime as dt
import json
import os
import re
import sys
import urllib.request

OWNER = "iamahsanmehmood"
UA = {"User-Agent": "openskp-badges (github.com/iamahsanmehmood/openskp)"}
# Repositories whose views are counted.
REPOS = ["openskp", "unreal-openskp", "blender-openskp", "freecad-openskp", "saie"]
# crates.io: versions before 1.11.0 were published by the crate name's previous
# owner, not by this repository's release workflow, so they are left out.
FIRST_OWN_CRATE = (1, 11, 0)


def get(url, headers=None):
    req = urllib.request.Request(url, headers={**UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8")


def get_json(url, headers=None):
    return json.loads(get(url, headers))


def short(n):
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M".replace(".0M", "M")
    if n >= 1000:
        return f"{n / 1000:.1f}k".replace(".0k", "k") if n < 100_000 else f"{round(n / 1000)}k"
    return str(n)


def badge(label, n, unit, color, logo=None):
    out = {"schemaVersion": 1, "label": label, "message": f"{short(n)} {unit}", "color": color}
    if logo:
        out.update(namedLogo=logo, logoColor="white")
    return out


def write(out_dir, name, data):
    with open(os.path.join(out_dir, name), "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, sort_keys=True)
        f.write("\n")


# ---------------------------------------------------------------- downloads

def pypi_total():
    # pepy.tech's exact all-time count (the README's monthly PyPI badge is pepy too).
    svg = get("https://static.pepy.tech/personalized-badge/openskp?period=total&units=NONE&left_text=d")
    nums = [int(x) for x in re.findall(r">(\d+)<", svg)]
    if not nums:
        raise RuntimeError("no number in the pepy badge")
    return max(nums)


def npm_total():
    # The npm API returns at most 18 months per request, so ask a year at a time.
    created = get_json("https://registry.npmjs.org/openskp")["time"]["created"][:10]
    start, today, total = dt.date.fromisoformat(created), dt.date.today(), 0
    while start <= today:
        end = min(start + dt.timedelta(days=364), today)
        d = get_json(f"https://api.npmjs.org/downloads/point/{start}:{end}/openskp")
        total += d.get("downloads", 0)
        start = end + dt.timedelta(days=1)
    return total


def nuget_total():
    d = get_json("https://azuresearch-usnc.nuget.org/query?q=packageid:OpenSkp&prerelease=true")
    return sum(p["totalDownloads"] for p in d["data"] if p["id"].lower() == "openskp")


def crates_total():
    versions = get_json("https://crates.io/api/v1/crates/openskp/versions")["versions"]
    own = [v for v in versions if tuple(int(x) for x in re.findall(r"\d+", v["num"])[:3]) >= FIRST_OWN_CRATE]
    return sum(v["downloads"] for v in own)


def pub_30_days():
    # pub.dev publishes only a 30-day count, no all-time total.
    return get_json("https://pub.dev/api/packages/openskp/score")["downloadCount30Days"]


def github_release_downloads(repo):
    total, page = 0, 1
    while True:
        # Unauthenticated requests from shared runners hit GitHub's rate limit.
        token = os.environ.get("GITHUB_TOKEN")
        auth = {"Authorization": f"Bearer {token}"} if token else {}
        rel = get_json(f"https://api.github.com/repos/{OWNER}/{repo}/releases?per_page=100&page={page}", auth)
        total += sum(a["download_count"] for r in rel for a in r["assets"])
        if len(rel) < 100:
            return total
        page += 1


def downloads(out_dir):
    counts = {
        "pypi": pypi_total(),
        "npm": npm_total(),
        "nuget": nuget_total(),
        "crates": crates_total(),
        "pub_30_days": pub_30_days(),
        "github_releases": github_release_downloads("openskp"),
    }
    total = sum(counts.values())
    write(out_dir, "downloads.json", {"date": dt.date.today().isoformat(), "total": total, **counts})
    write(out_dir, "downloads-total.json", badge("downloads", total, "total", "2f80ed"))
    write(out_dir, "downloads-crates.json", badge("crates.io", counts["crates"], "downloads", "e43716", "rust"))
    print(json.dumps({"total": total, **counts}))


# -------------------------------------------------------------------- views

def views(out_dir):
    token = os.environ.get("TRAFFIC_TOKEN")
    if not token:
        print("TRAFFIC_TOKEN is not set; skipping the view badges.")
        return
    path = os.path.join(out_dir, "views-history.json")
    # GitHub keeps only the last 14 days, so every run adds them to a history
    # kept on the badges branch; the badge shows views since the history began.
    history = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {}
    auth = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    for repo in REPOS:
        days = get_json(f"https://api.github.com/repos/{OWNER}/{repo}/traffic/views", auth)["views"]
        h = history.setdefault(repo, {})
        for d in days:
            h[d["timestamp"][:10]] = [d["count"], d["uniques"]]
        n = sum(v[0] for v in h.values())
        write(out_dir, f"views-{repo}.json", badge("views", n, "since " + dt.date.fromisoformat(min(h)).strftime("%b %Y"), "6f42c1"))
        print(f"{repo}: {n} views since {min(h)}")
    write(out_dir, "views-history.json", history)


if __name__ == "__main__":
    kind, out = sys.argv[1], sys.argv[2]
    os.makedirs(out, exist_ok=True)
    {"downloads": downloads, "views": views}[kind](out)
