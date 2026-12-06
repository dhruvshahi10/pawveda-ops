"""YouTube Shorts test kit (overnight pass 7, 7 Dec 2026).

Picks the reels most likely to hold a Shorts viewer and gets them ready to upload by hand:
- selection: reels with at least MIN_VIEWS views, ranked by Instagram average watch time
  (Shorts ranks on retention, so the test uses our best-held reels, not our most-viewed ones);
- downloads each reel's video (our own media, read with our own token) into youtube/kit/;
- writes youtube/KIT.md: title (<=100 chars, no < or >), description, the disclosure answer,
  and the Instagram permalink, one block per Short.

The video files are NOT committed (the repo is public and they are large); the workflow
shorts-kit.yml uploads them as one downloadable artifact. KIT.md is committed.

Uploads stay manual: videos.insert from an unverified API project is forced private until a
Google audit, and the YouTube channel is Dhruv's to create (doc 33 §5).
"""
import glob
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(__file__))
from common import DRY, graph, log, path  # noqa: E402

MIN_VIEWS = 300
HOW_MANY = int(os.environ.get("HOW_MANY", "5"))
WAITLIST = "https://dhruvshahi10.github.io/pawveda-ops/"
DISCLOSE = ("Visuals in this Short are AI-generated or AI-assisted. PawVeda helps you decide when "
            "to see a vet; it does not replace one.")


def latest_reels():
    best = {}
    for f in sorted(glob.glob(path("metrics", "2026-*.json")) + glob.glob(path("metrics", "20[3-9]*.json"))):
        try:
            for p in json.load(open(f)).get("posts", []):
                if p.get("type") == "reel":
                    best[p["media_id"]] = p
        except Exception:
            continue
    r = [p for p in best.values() if (p.get("views") or 0) >= MIN_VIEWS and p.get("ig_reels_avg_watch_time")]
    return sorted(r, key=lambda p: -p["ig_reels_avg_watch_time"])


def clean_title(hook):
    t = re.sub(r"[<>]", "", (hook or "").split("\n")[0]).strip()
    return t if len(t) <= 100 else t[:97].rstrip() + "..."


def describe(caption):
    c = (caption or "").replace("link in bio", WAITLIST).replace("Link in bio", WAITLIST)
    c = re.sub(r"[<>]", "", c).strip()
    return f"{c}\n\n{DISCLOSE}\n\n#Shorts"


def main():
    picks = latest_reels()[:HOW_MANY]
    os.makedirs(path("youtube", "kit"), exist_ok=True)
    out = ["# YouTube Shorts test kit", "",
           f"Built by `ops/shorts_kit.py`. {len(picks)} reels with at least {MIN_VIEWS} views, ranked by "
           "Instagram average watch time. Upload by hand in YouTube Studio (or the YouTube app), one a day.",
           "", "For every upload: **Altered or synthetic content → Yes**. **Made for kids → No**. "
           "Paste the title and description below as they are.", ""]
    for i, p in enumerate(picks, 1):
        fname = f"{i:02d}-{p['media_id']}.mp4"
        caption, got = "", False
        if not DRY:
            try:
                m = graph("GET", p["media_id"], {"fields": "media_url,caption"}) or {}
                caption = m.get("caption") or ""
                if m.get("media_url"):
                    import requests
                    r = requests.get(m["media_url"], timeout=120)
                    r.raise_for_status()
                    open(path("youtube", "kit", fname), "wb").write(r.content)
                    got = True
            except Exception as err:
                log("could not fetch", p["media_id"], str(err)[:150])
        out += [f"## {i}. {clean_title(p.get('hook'))}", "",
                f"- File: `{fname}`" + ("" if got else " (not downloaded in this run)"),
                f"- Instagram: {p.get('permalink')} — avg watch {p['ig_reels_avg_watch_time']/1000:.1f} s, "
                f"{p.get('views')} views", "", "Title:", "", "```", clean_title(p.get("hook")), "```", "",
                "Description:", "", "```", describe(caption or p.get("hook")), "```", ""]
    open(path("youtube", "KIT.md"), "w").write("\n".join(out))
    log("shorts kit:", len(picks), "reels")


if __name__ == "__main__":
    main()
