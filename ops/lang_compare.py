"""Hindi vs English comparison for the animated series (18 Dec 2026, Dhruv: "compare both performances for all").

Pairs queue entries by topic: ids like 2026-12-20-hi-cat-crocin and 2026-12-27-en-cat-crocin share the topic
"cat-crocin". For each post it takes the reading nearest to 48 hours after publishing (fair across ages) and the
newest reading. No API calls; reads files the daily workflow already writes.
Writes metrics/lang-compare.json and metrics/LANG-COMPARE.md.  Run: python3 ops/lang_compare.py
"""
import glob, json, os, re, statistics as st
import datetime as dt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
F = ["views", "reach", "ig_reels_avg_watch_time", "reels_skip_rate", "likes", "comments", "shares", "saved"]
LABEL = {"views": "Views", "reach": "Reach", "ig_reels_avg_watch_time": "Avg watch (s)", "reels_skip_rate": "Skip %",
         "likes": "Likes", "comments": "Comments", "shares": "Shares", "saved": "Saves"}
PAT = re.compile(r"^\d{4}-\d{2}-\d{2}-(hi|en)-(.+)$")


def load(rel, default):
    try:
        return json.load(open(os.path.join(ROOT, rel), encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def ts(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00").replace("+0000", "+00:00"))


def main():
    published = load("state/published.json", {})
    snaps = []
    for f in sorted(glob.glob(os.path.join(ROOT, "metrics", "2026-*.json")) + glob.glob(os.path.join(ROOT, "metrics", "202[7-9]-*.json"))):
        d = json.load(open(f, encoding="utf-8"))
        if d.get("read_at"): snaps.append((ts(d["read_at"]), {p["media_id"]: p for p in d.get("posts", []) if p.get("media_id")}))
    arms = {}
    for pid, v in published.items():
        m = PAT.match(pid)
        if not m or not v.get("media_id"): continue
        lang, topic = m.groups(); pub = ts(v["published_at"])
        reads = [(t, s[v["media_id"]]) for t, s in snaps if v["media_id"] in s and t > pub]
        if not reads: arms.setdefault(topic, {})[lang] = {"id": pid, "published_at": v["published_at"], "pending": True}; continue
        at48 = min(reads, key=lambda r: abs((r[0] - pub).total_seconds() - 48 * 3600))
        pick = lambda p: {k: (round(p.get(k) / 1000, 1) if k == "ig_reels_avg_watch_time" and p.get(k) is not None else p.get(k)) for k in F}
        arms.setdefault(topic, {})[lang] = {"id": pid, "published_at": v["published_at"], "permalink": v.get("permalink"),
                                            "hours_at_48h_read": round((at48[0] - pub).total_seconds() / 3600),
                                            "at_48h": pick(at48[1]), "newest": pick(reads[-1][1])}
    def med(lang, k):
        xs = [a[lang]["at_48h"][k] for a in arms.values() if lang in a and not a[lang].get("pending") and a[lang]["at_48h"].get(k) is not None]
        return round(st.median(xs), 1) if xs else None
    summary = {lang: {k: med(lang, k) for k in F} for lang in ("hi", "en")}
    pairs = sum(1 for a in arms.values() if all(l in a and not a[l].get("pending") for l in ("hi", "en")))
    out = {"note": "readings nearest 48 h after publishing; newest reading kept too", "pairs_complete": pairs,
           "median_at_48h": summary, "topics": arms}
    json.dump(out, open(os.path.join(ROOT, "metrics", "lang-compare.json"), "w"), ensure_ascii=False, indent=1)
    md = ["# Hindi vs English, animated series", "",
          f"Readings nearest 48 hours after each post. Complete pairs: {pairs}.", "",
          "| Median at 48 h | " + " | ".join(LABEL[k] for k in F) + " |", "|---" * (len(F) + 1) + "|"]
    for lang, name in (("hi", "Hindi"), ("en", "English")):
        md.append(f"| {name} | " + " | ".join("" if summary[lang][k] is None else str(summary[lang][k]) for k in F) + " |")
    md += ["", "| Topic | Lang | " + " | ".join(LABEL[k] for k in F) + " |", "|---" * (len(F) + 2) + "|"]
    for topic, a in sorted(arms.items()):
        for lang in ("hi", "en"):
            r = a.get(lang)
            if not r: md.append(f"| {topic} | {lang} | " + " | ".join("not posted" if i == 0 else "" for i in range(len(F))) + " |"); continue
            if r.get("pending"): md.append(f"| {topic} | {lang} | " + " | ".join("waiting for a reading" if i == 0 else "" for i in range(len(F))) + " |"); continue
            md.append(f"| {topic} | {lang} | " + " | ".join("" if r["at_48h"][k] is None else str(r["at_48h"][k]) for k in F) + " |")
    open(os.path.join(ROOT, "metrics", "LANG-COMPARE.md"), "w").write("\n".join(md) + "\n")
    print(f"pairs complete {pairs}; topics {len(arms)}")


if __name__ == "__main__":
    main()
