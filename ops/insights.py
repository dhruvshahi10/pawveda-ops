"""Daily numbers, straight from Instagram, so the weekly review no longer depends on Business Suite's
reach column (which Meta has announced it is removing). Writes metrics/<date>.json and metrics/latest.json."""
from common import load, save, now, log, graph, GraphError, IG_ID, DRY, IST

# reels_skip_rate (share of views that left inside 3 s) added 7 Dec 2026 (reposts dropped the same day: null on every post, and asking for it forced a slow per-metric fallback) (doc 50 pass 2; doc 40 run 2's
# trial): the only direct mark for a reel's first seconds. Meta marks skip rate as estimated; fetch() records a refused
# metric as None without losing the others.
REEL = ["reach", "views", "likes", "comments", "shares", "saved", "total_interactions",
        "ig_reels_avg_watch_time", "ig_reels_video_view_total_time", "reels_skip_rate"]
FEED = ["reach", "views", "likes", "comments", "shares", "saved", "total_interactions"]
# Stories (added 7 Dec 2026, overnight pass 1): 18 of 18 logged stories had no number, because /media never
# returns stories and story insights vanish 24 h after posting. This daily run (00:05 IST) is inside 24 h of every
# story posted that day, so it reads them from /stories and keeps them in metrics/stories.json for good.
# Values under 5 come back as error 10; fetch() records those as None.
STORY = ["reach", "views", "replies", "shares", "follows", "profile_visits", "navigation", "total_interactions"]


def all_media(fields):
    """Every post on the account, following paging (the old single call stopped at the 50 newest)."""
    out, page = [], graph("GET", f"{IG_ID}/media", {"fields": fields, "limit": 50})
    while True:
        out += page.get("data", [])
        nxt = (page.get("paging") or {}).get("next")
        if not nxt or len(out) >= 1000:
            return out
        page = graph("GET", nxt)


def read_stories():
    try:
        live = graph("GET", f"{IG_ID}/stories", {"fields": "id,media_type,permalink,timestamp"}).get("data", [])
    except GraphError as e:
        log("stories read failed:", e)
        return 0
    kept = load("metrics/stories.json", {})
    for s in live:
        row = {"media_id": s["id"], "timestamp": s.get("timestamp"), "permalink": s.get("permalink"),
               "read_at": now().isoformat()}
        row.update(fetch(s["id"], STORY))
        kept[s["id"]] = row
    save("metrics/stories.json", kept)
    return len(live)


def fetch(mid, metrics):
    out = {}
    try:
        res = graph("GET", f"{mid}/insights", {"metric": ",".join(metrics)})
        for d in res.get("data", []):
            v = d.get("values", [{}])[0].get("value") if d.get("values") else d.get("total_value", {}).get("value")
            out[d["name"]] = v
        return out
    except GraphError as e:                    # one unsupported metric fails the whole call: fall back one by one
        for m in metrics:
            try:
                res = graph("GET", f"{mid}/insights", {"metric": m})
                d = res.get("data", [{}])[0]
                out[m] = d.get("values", [{}])[0].get("value") if d.get("values") else d.get("total_value", {}).get("value")
            except GraphError:
                out[m] = None
        return out


def main():
    if DRY:
        log("DRY RUN: insights idle")
        return
    acct = graph("GET", "me", {"fields": "username,name,biography,website,followers_count,follows_count,media_count"})
    media = all_media("id,caption,media_type,media_product_type,permalink,timestamp")
    rows = []
    for m in media:
        is_reel = m.get("media_product_type") == "REELS"
        r = {"media_id": m["id"], "permalink": m.get("permalink"), "timestamp": m.get("timestamp"),
             "type": "reel" if is_reel else m.get("media_type", "").lower(),
             "hook": (m.get("caption") or "").split("\n")[0][:120]}
        r.update(fetch(m["id"], REEL if is_reel else FEED))
        rows.append(r)
    day = now().astimezone(IST).strftime("%Y-%m-%d")
    snap = {"read_at": now().isoformat(), "account": acct, "posts": rows}
    save(f"metrics/{day}.json", snap)
    save("metrics/latest.json", snap)
    log("insights saved:", len(rows), "posts, followers", acct.get("followers_count"))
    log("stories read:", read_stories())


if __name__ == "__main__":
    main()
