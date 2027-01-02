"""The one honest scoreboard (overnight 10x, pass 1, 7 Dec 2026).

Every run used to total the bar its own way: some summed metrics/latest.json (the 50 newest posts only),
some counted the publisher's own first comments as comments, and nobody computed the run rate the bar
needs. This script does it once, the same way every day, from files already in the repo. No API calls.

Writes metrics/scoreboard.json (for scheduled tasks and the House app) and metrics/SCOREBOARD.md (for people).
Run: python3 ops/scoreboard.py            (the daily workflow runs it after insights)
"""
import glob, json, os, statistics as st, collections
import datetime as dt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
BAR = {"views": 1_000_000, "comments_by_people": 10_000, "likes": 100_000, "shares": 100_000}
BAR_DATE = dt.date(2026, 12, 31)
CHECKPOINTS = [  # 00-OPERATING-MANUAL, ownership rule
    ("2026-11-22", "first share; one reel past 1,000 reach"),
    ("2026-11-30", "one reel past 10,000 views; 100 comments by people"),
    ("2026-12-15", "one reel past 100,000 views; 1,000 shares"),
    ("2026-12-31", "the bar"),
]
FUN_RETIRE_REACH = 20  # 47 / 00: a fun-lane format at median reach <= 20 after two posts is retired


def load(rel, default):
    try:
        with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def med(xs):
    xs = [x for x in xs if x is not None]
    return st.median(xs) if xs else None


def main(today=None):
    today = today or dt.datetime.now(IST).date()
    snaps = sorted(glob.glob(os.path.join(ROOT, "metrics", "20[0-9][0-9]-[0-9][0-9]-[0-9][0-9].json")))
    newest, cum, followers = {}, [], None
    for f in snaps:
        d = json.load(open(f, encoding="utf-8"))
        for p in d.get("posts", []):
            if p.get("media_id"): newest[p["media_id"]] = p          # each post's newest reading from any snapshot
        followers = d.get("account", {}).get("followers_count", followers)
        cum.append((os.path.basename(f)[:10], sum((p.get("views") or 0) for p in newest.values()),
                    d.get("account", {}).get("followers_count")))
    posts = list(newest.values())
    tot = {k: sum((p.get(k) or 0) for p in posts) for k in ["views", "reach", "likes", "comments", "shares", "saved"]}

    published = load("state/published.json", {})
    queue = load("queue/schedule.json", [])
    queue = queue.get("posts", queue) if isinstance(queue, dict) else queue
    by_id = {e.get("id"): e for e in queue if e.get("id")}
    media_ids = set(newest)
    own_first = sum(1 for v in published.values() if v.get("first_comment_id") and v.get("media_id") in media_ids)
    # the comment desk's own replies (pass 4) are comments too; they are not people
    desk_replies = sum(1 for v in load("state/comments.json", {}).get("replied", {}).values() if v.get("by") == "auto")
    tot["comments_by_people"] = max(0, tot["comments"] - own_first - desk_replies)

    # run rate from the cumulative views series (newest reading per post, per snapshot day)
    def rate(days):
        if len(cum) < 2:
            return None
        end_day, end_v, _ = cum[-1]
        target = (dt.date.fromisoformat(end_day) - dt.timedelta(days=days)).isoformat()
        start = next((c for c in cum if c[0] >= target), cum[0])
        span = (dt.date.fromisoformat(end_day) - dt.date.fromisoformat(start[0])).days or 1
        return round((end_v - start[1]) / span)
    r7, r14 = rate(7), rate(14)
    days_left = max(1, (BAR_DATE - today).days + 1)
    bar = {}
    for k, need in BAR.items():
        have = tot[k]
        bar[k] = {"have": have, "need": need, "pct": round(100 * have / need, 2),
                  "per_day_needed": round(max(0, need - have) / days_left)}
    proj = tot["views"] + (r7 or 0) * days_left

    # reach by lane: published entry joined to queue entry and newest metrics
    lanes = collections.defaultdict(list)
    sends = collections.defaultdict(lambda: [0, 0])   # shares, reach per lane (Round 2 target: above 3 per 1,000)
    for pid, p in published.items():
        e = by_id.get(pid, {})
        lane = e.get("lane") or e.get("maker") or ("open-desk" if e.get("desk") == "open" or "-open-" in pid
                                                    else "lofi" if "lofi" in pid else "house")
        key = f'{p.get("kind")}/{lane}'
        m = newest.get(p.get("media_id"))
        lanes[key].append(m.get("reach") if m else None)
        if m:
            sends[key][0] += m.get("shares") or 0
            sends[key][1] += m.get("reach") or 0
    # reach by shape (overnight pass 8): the unit the house keeps or kills; "breakouts" = reach 900+
    shapes = collections.defaultdict(list)
    for pid, p in published.items():
        m = newest.get(p.get("media_id"))
        shapes[by_id.get(pid, {}).get("shape", "untagged")].append(m.get("reach") if m else None)
    shape_rows = {k: {"posts": len(v), "median_reach": med(v), "max_reach": max([x for x in v if x is not None], default=None),
                      "reach_900_plus": sum(1 for x in v if x and x >= 900)}
                  for k, v in sorted(shapes.items(), key=lambda kv: -len(kv[1]))}
    # the learning loop (overnight pass 9): predictions scored, test arms counted, a verdict anyone can recompute
    import re as _re
    calib = {"inside": 0, "below": 0, "above": 0, "share_predicted": 0, "share_happened": 0}
    tests = collections.defaultdict(list)
    recent = []
    for pid, p in published.items():
        e = by_id.get(pid, {})
        m = newest.get(p.get("media_id"))
        if not m or p.get("kind") != "reel":
            continue
        r = m.get("reach") or 0
        pr = e.get("predicted") if isinstance(e.get("predicted"), str) else ""
        mm = _re.search(r"reach\s*([\d,]+)\s*[-\u2013]\s*([\d,]+)", pr)
        if mm:
            a_, b_ = (int(x.replace(",", "")) for x in mm.groups())
            calib["inside" if a_ <= r <= b_ else "below" if r < a_ else "above"] += 1
        if "share" in pr:
            calib["share_predicted"] += 1
            calib["share_happened"] += 1 if (m.get("shares") or 0) > 0 else 0
        if e.get("test"):
            tests[e["test"]].append(r)
        verdict = "breakout (900+)" if r >= 900 else "middle (200-899)" if r >= 200 else "first pool only (<200)"
        recent.append({"id": pid, "shape": e.get("shape"), "reach": r, "auto_verdict": verdict})
    recent = sorted(recent, key=lambda x: x["id"])[-14:]
    test_rows = {k: {"n": len(v), "median_reach": med(v), "max": max(v)} for k, v in sorted(tests.items())}
    _ld = sorted((pid, (newest.get(p.get("media_id")) or {}).get("reach")) for pid, p in published.items()
                 if by_id.get(pid, {}).get("shape") == "lane-dog-story")
    _ld = [r for _, r in _ld if r is not None]
    _last10 = _ld[-10:]
    base_rate_line = (f"lane-dog story {sum(r >= 900 for r in _ld)} of {len(_ld)} past 900 overall, "
                      f"{sum(r >= 900 for r in _last10)} of {len(_last10)} in the last 10; every other reel shape "
                      f"{sum(v['reach_900_plus'] for k, v in shape_rows.items() if k not in ('lane-dog-story',))} past 900")
    learning = {"predictions": calib, "tests": test_rows, "recent_auto_verdicts": recent,
                          "base_rates": base_rate_line}
    lane_rows = {k: {"posts": len(v), "measured": sum(x is not None for x in v), "median_reach": med(v),
                     "max_reach": max([x for x in v if x is not None], default=None),
                     "shares": sends[k][0],
                     "sends_per_1000_reach": round(1000 * sends[k][0] / sends[k][1], 2) if sends[k][1] else None}
                 for k, v in sorted(lanes.items())}

    # fun-lane retire check, per format (47 §3): entries carry "lane": "fun" and a "format" or "series" name
    fun = collections.defaultdict(list)
    for pid, p in published.items():
        e = by_id.get(pid, {})
        if e.get("lane") == "fun":
            m = newest.get(p.get("media_id"))
            fun[e.get("fun_format") or e.get("series") or e.get("format_note") or pid].append(m.get("reach") if m else None)
    fun_flags = [{"format": k, "posts": len(v), "median_reach": med(v)} for k, v in fun.items()
                 if len(v) >= 2 and (med(v) or 0) <= FUN_RETIRE_REACH]

    # queue truth: an unbroken run of days with a REEL queued, not just any entry (a story is not a reach post)
    sched = [e for e in queue if e.get("status") == "scheduled"]
    def run_days(pred):
        days, d = 0, today + dt.timedelta(days=1)
        have = {(e.get("slot") or "")[:10] for e in sched if pred(e)}
        while d.isoformat() in have:
            days, d = days + 1, d + dt.timedelta(days=1)
        return days
    reel_days = run_days(lambda e: e.get("kind") == "reel")
    any_days = run_days(lambda e: True)
    last_reel = max(((e.get("slot") or "")[:10] for e in sched if e.get("kind") == "reel"), default=None)
    per_day = collections.defaultdict(collections.Counter)
    for e in sched:
        per_day[(e.get("slot") or "")[:10]][e.get("kind")] += 1

    # measurement health
    have_days = {os.path.basename(f)[:10] for f in snaps}
    first = dt.date.fromisoformat(min(have_days)) if have_days else today
    missing = [(first + dt.timedelta(days=i)).isoformat() for i in range((today - first).days)
               if (first + dt.timedelta(days=i)).isoformat() not in have_days][-10:]
    log = [json.loads(l) for l in open(os.path.join(ROOT, "metrics", "learning-log.jsonl"), encoding="utf-8") if l.strip()] \
        if os.path.exists(os.path.join(ROOT, "metrics", "learning-log.jsonl")) else []
    cutoff = (today - dt.timedelta(days=14)).isoformat()
    recent = [l for l in log if l.get("date", "") >= cutoff and l.get("format") == "reel"]
    stories_logged = [l for l in log if l.get("format") == "story_video"]
    acct = load("metrics/latest.json", {}).get("account", {})
    story_rows = [r for r in load("metrics/stories.json", {}).values() if r.get("reach") is not None]
    health = {
        "posts_on_account": acct.get("media_count"), "posts_with_numbers": len(posts),
        "missing_snapshot_days": missing,
        "reels_14d_logged": len(recent), "reels_14d_with_prediction": sum(1 for l in recent if l.get("predicted")),
        "stories_logged": len(stories_logged), "stories_with_any_number": sum(1 for l in stories_logged if l.get("reach") is not None),
        "stories_read_from_api": len(story_rows),
        "story_replies": sum((r.get("replies") or 0) for r in story_rows),
        "story_follows": sum((r.get("follows") or 0) for r in story_rows),
        "publisher_first_comments_counted_out": own_first,
        "reels_with_skip_rate": sum(1 for p in posts if p.get("type") == "reel" and p.get("reels_skip_rate") is not None),
    }

    # profile conversion: followers gained per 1,000 new views over the last 14 days, and whether the profile is set
    f14 = next((c for c in cum if c[0] >= (today - dt.timedelta(days=14)).isoformat()), None)
    if f14 and cum and cum[-1][1] > f14[1] and f14[2] is not None and cum[-1][2] is not None:
        health["follows_per_1000_views_14d"] = round(1000 * (cum[-1][2] - f14[2]) / (cum[-1][1] - f14[1]), 2)
    health["learning"] = learning
    health["profile"] = {"name": acct.get("name"), "bio_set": bool(acct.get("biography")), "link": acct.get("website")} \
        if "biography" in acct or "website" in acct else "not read yet (insights reads it from 8 Dec)"

    # the comment desk and DM desk, so a blind desk shows up (pass 4: it had seen nothing since 20 Oct and no one knew)
    cstate = load("state/comments.json", {"seen": {}, "replied": {}})
    heldl = load("state/held.json", [])
    health["comment_desk"] = {"seen": len(cstate.get("seen", {})), "auto_replied": sum(1 for v in cstate.get("replied", {}).values() if v.get("by") == "auto"),
                              "held_waiting": sum(1 for h in heldl if h.get("status") == "held"),
                              "dm": load("state/dm_status.json", {"ok": None, "meaning": "DM desk has not run yet"})}

    # beyond our own feed (overnight pass 7): link health, collab posts, unlock distances
    links = load("state/links.json", {})
    q_all = load("queue/schedule.json", [])
    beyond = {"waitlist_loads": links.get("waitlist_ok"), "join_pawveda_in_live": (links.get("join") or {}).get("points_at_github_pages"),
              "pawveda_in_parked": (links.get("apex") or {}).get("parked"), "links_what_to_do": links.get("what_to_do", "link check has not run yet"),
              "collab_posts_published": sum(1 for e in q_all if e.get("collaborators") and e.get("status") == "published"),
              "collab_posts_queued": sum(1 for e in q_all if e.get("collaborators") and e.get("status") == "scheduled"),
              "unlocks": [{"what": "Trial Reels (reported threshold for professional accounts; check in the app)", "need_followers": 200,
                           "have": followers, "left": max(0, 200 - (followers or 0))}],
              "youtube_kit": "youtube/KIT.md" if os.path.exists(os.path.join(ROOT, "youtube", "KIT.md")) else "not built (Actions -> shorts-kit)"}
    health["beyond_feed"] = beyond

    cps = []
    best_views = max((p.get("views") or 0) for p in posts) if posts else 0
    best_reach = max((p.get("reach") or 0) for p in posts) if posts else 0
    for date, what in CHECKPOINTS:
        if date == "2026-11-22":
            met = tot["shares"] >= 1 and best_reach >= 1000
        elif date == "2026-11-30":
            met = best_views >= 10_000 and tot["comments_by_people"] >= 100
        elif date == "2026-12-15":
            met = best_views >= 100_000 and tot["shares"] >= 1_000
        else:
            met = all(bar[k]["have"] >= bar[k]["need"] for k in bar)
        state = "met" if met else ("missed" if today.isoformat() > date else "open")
        cps.append({"by": date, "what": what, "state": state})

    out = {"built_at": dt.datetime.now(dt.timezone.utc).isoformat(), "today_ist": today.isoformat(),
           "followers": followers, "totals": tot, "bar": bar, "days_left": days_left,
           "views_per_day_7d": r7, "views_per_day_14d": r14, "projected_views_31_dec": proj,
           "best_reel_views": best_views, "best_reach": best_reach, "checkpoints": cps,
           "queue": {"reel_days_unbroken": reel_days, "any_post_days_unbroken": any_days, "last_reel_queued": last_reel,
                     "per_day": {d: dict(c) for d, c in sorted(per_day.items())}},
           "lanes": lane_rows, "shapes": shape_rows, "fun_lane_retire_flags": fun_flags, "measurement": health}
    json.dump(out, open(os.path.join(ROOT, "metrics", "scoreboard.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    L = [f"# PawVeda scoreboard, {today.isoformat()}", "",
         "Built by `ops/scoreboard.py` from the repo's own files. Every post's newest reading from any snapshot;",
         "comments are **by people** (the publisher's own first comments are taken out).", "",
         "| Bar by 31 Dec | Have | Need | % | Needed per day from today |", "|---|---|---|---|---|"]
    for k, b in bar.items():
        L.append(f"| {k.replace('_', ' ')} | {b['have']:,} | {b['need']:,} | {b['pct']}% | {b['per_day_needed']:,} |")
    L += ["", f"Views per day, last 7 days: **{(r7 or 0):,}** (14 days: {(r14 or 0):,}). At that rate the account ends 31 Dec near "
              f"**{proj:,} views**, {round(100 * proj / BAR['views'], 1)}% of the bar. Followers: {followers}.", "",
          "| Checkpoint | By | State |", "|---|---|---|"]
    L += [f"| {c['what']} | {c['by']} | {c['state']} |" for c in cps]
    L += ["", f"**Queue:** {reel_days} unbroken day(s) with a reel queued from tomorrow (any post: {any_days}); "
              f"last reel queued {last_reel}. A day with only a story is not a reach day.", "",
          "| Lane | Posts | Measured | Median reach | Max | Shares | Sends per 1,000 reach |", "|---|---|---|---|---|---|---|"]
    L += [f"| {k} | {v['posts']} | {v['measured']} | {v['median_reach']} | {v['max_reach']} | {v['shares']} | "
          f"{v['sends_per_1000_reach']} |" for k, v in lane_rows.items()]
    L += ["", "| Shape (pass 8) | Posts | Median reach | Max | Reach 900+ |", "|---|---|---|---|---|"]
    L += [f"| {k} | {v['posts']} | {v['median_reach']} | {v['max_reach']} | {v['reach_900_plus']} |" for k, v in shape_rows.items()]
    lr = learning
    c = lr["predictions"]
    L += ["", f"**Predictions (pass 9):** reach inside the written range {c['inside']}, below {c['below']}, above {c['above']}; "
              f"a share predicted {c['share_predicted']} times, happened {c['share_happened']}. Write the next range from the base rate: "
              f"{lr['base_rates']}.", "", "| Test tag | Reels | Median reach | Max |", "|---|---|---|---|"]
    L += [f"| {k} | {v['n']} | {v['median_reach']} | {v['max']} |" for k, v in lr["tests"].items()]
    L += ["", "Last 14 reels, verdict by band (copy these into the learning log; do not re-judge): " +
          "; ".join(f"{x['id']} {x['reach']} {x['auto_verdict']}" for x in lr["recent_auto_verdicts"])]
    tot_reach = sum(x[1] for x in sends.values())
    L += ["", f"**Sends per 1,000 reach, all posts:** {round(1000 * tot['shares'] / tot_reach, 2) if tot_reach else None} "
              "(Round 2 target, `39` §7: above 3; 2026 guides call 20 per 1,000 viral)."]
    if fun_flags:
        L += ["", "**Fun-lane formats at the 47 retire line** (median reach <= 20 after two posts): "
              + "; ".join(f"{f['format']} ({f['posts']} posts, median {f['median_reach']})" for f in fun_flags)]
    L += ["", "**Measurement health:** "
          f"{health['posts_with_numbers']} of {health['posts_on_account']} posts have numbers; "
          f"missing snapshot days {', '.join(missing) or 'none'}; "
          f"reels in the last 14 days with a written prediction {health['reels_14d_with_prediction']} of {health['reels_14d_logged']}; "
          f"stories with any number {health['stories_with_any_number']} of {health['stories_logged']} logged "
          f"(read from the API since 7 Dec: {health['stories_read_from_api']}, replies {health['story_replies']}, "
          f"follows {health['story_follows']}). "
          f"Followers per 1,000 new views, last 14 days: {health.get('follows_per_1000_views_14d')}. "
          f"Profile: {health['profile']}. "
          f"Comment desk: {health['comment_desk']['seen']} comments by people seen, {health['comment_desk']['auto_replied']} answered, "
          f"{health['comment_desk']['held_waiting']} held for Dhruv; DMs: "
          f"{('readable, ' + str(health['comment_desk']['dm'].get('new_conversations_with_a_reply')) + ' new to answer in the app') if health['comment_desk']['dm'].get('ok') else health['comment_desk']['dm'].get('meaning') or health['comment_desk']['dm'].get('error')}.", ""]
    b = health["beyond_feed"]
    L += ["## Beyond our own feed", "",
          f"Waitlist loads: {b['waitlist_loads']}. join.pawveda.in live: {b['join_pawveda_in_live']}. "
          f"pawveda.in parked: {b['pawveda_in_parked']}. {b['links_what_to_do']}", "",
          f"Collab posts published {b['collab_posts_published']}, queued {b['collab_posts_queued']}. "
          f"Trial Reels: {b['unlocks'][0]['left']} followers to go. YouTube kit: {b['youtube_kit']}.", ""]
    open(os.path.join(ROOT, "metrics", "SCOREBOARD.md"), "w", encoding="utf-8").write("\n".join(L))
    print(f"scoreboard: views {tot['views']:,} ({bar['views']['pct']}%), comments by people {tot['comments_by_people']}, "
          f"shares {tot['shares']}, reel days queued {reel_days}, projection {proj:,}")


if __name__ == "__main__":
    main()
