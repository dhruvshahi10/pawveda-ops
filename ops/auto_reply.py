"""One fixed reply to people who message a word we advertised in a story (added 1 Jan 2027, owner's yes that day).

The words, the exact text and the dates live in queue/auto_reply.json; set "active" to false there to stop it.
Only short messages count, so a real question, and above all a health question, is left for the owner to answer.
Each person gets the text once. Nobody is messaged who did not write first, or after Meta's 24-hour window.

This repo and its run logs are PUBLIC: no name, id or message text is ever logged or saved. state/auto_reply.json holds
counts, and a keyed hash per person (the key is the private token) that stops a second reply.
"""
import hashlib, hmac, re, time
from datetime import timedelta
import common as c

MAX_WORDS = 6      # longer than this is a real message
MAX_SENDS = 40     # per run
WINDOW = timedelta(hours=23)


def when(ts):
    return c.parse(re.sub(r"([+-]\d\d)(\d\d)$", r"\1:\2", ts))


def wanted(text, words):
    w = re.sub(r"[^\w\s\u0900-\u097F]", " ", text or "").upper().split()
    return 0 < len(w) <= MAX_WORDS and any(x.upper() in w for x in words)


def tag(pid):
    return hmac.new(c.TOKEN.encode(), str(pid).encode(), hashlib.sha256).hexdigest()[:20]


def clean(e):
    return re.sub(r"\d{6,}", "#", str(e))[:200]


def pick(msgs, rule, is_me, t):
    """The id to answer in one conversation, or None. msgs in any order."""
    msgs = sorted((m for m in msgs if m.get("created_time")), key=lambda m: when(m["created_time"]))
    ask = None
    for m in msgs:
        frm = m.get("from") or {}
        if is_me(frm):
            ask = None                                   # answered after the ask, by us or by hand
            if (m.get("message") or "").strip() == rule["message"]:
                return None                              # already had this text
            continue
        at = when(m["created_time"])
        if wanted(m.get("message"), rule["words"]) and at >= when(rule["from"]) and timedelta(0) <= t - at <= WINDOW:
            ask = frm.get("id")
    return ask


def read(conv):
    return c.graph("GET", f"{conv}/messages", {"fields": "from,created_time,message", "limit": 20}).get("data", [])


def main():
    rules = [r for r in c.load("queue/auto_reply.json", {}).values() if r.get("active")]
    t = c.now()
    rules = [r for r in rules if when(r["from"]) <= t <= when(r["until"])]
    if c.DRY or not rules:
        c.log("auto reply: idle")
        return
    before = c.load("state/auto_reply.json", {})
    st = dict({"sent": 0, "arrived_check": None, "people": []}, **before)
    st["people"] = list(st["people"])
    sent = 0
    try:
        me = c.graph("GET", "me", {"fields": "user_id,username"})
        mine = {str(me.get("user_id") or ""), str(me.get("id") or ""), c.IG_ID} - {""}
        name = me.get("username")
        is_me = lambda f: str(f.get("id") or "") in mine or (name and f.get("username") == name)
        convs, after = [], None
        for _ in range(4):
            p = {"platform": "instagram", "fields": "id,updated_time", "limit": 50}
            if after:
                p["after"] = after
            page = c.graph("GET", "me/conversations", p)
            convs += page.get("data", [])
            after = ((page.get("paging") or {}).get("cursors") or {}).get("after") if (page.get("paging") or {}).get("next") else None
            if not after:
                break
        for v in convs:
            if v.get("updated_time") and t - when(v["updated_time"]) > timedelta(hours=24):
                continue
            msgs = read(v["id"])
            for r in rules:
                pid = pick(msgs, r, is_me, t)
                if not pid or tag(pid) in st["people"] or sent >= MAX_SENDS:
                    continue
                st["people"].append(tag(pid))            # before sending: better no reply than two
                # no retries: a timeout after Meta took the message must not send it twice
                try:
                    c.graph("POST", "me/messages", json_body={"recipient": {"id": pid}, "message": {"text": r["message"]}}, retries=0)
                except c.GraphError as e:
                    if re.match(r"4\d\d\b", str(e)):    # Meta refused it, so nothing went out: free to try again later
                        st["people"].remove(tag(pid))
                    raise
                sent += 1
                st["sent"] += 1
                st["last_sent_at"] = c.now().isoformat()
                if st["arrived_check"] is not True:      # the first ones are read back before any more go out
                    for wait in (3, 6, 12):
                        time.sleep(wait)
                        st["arrived_check"] = any(is_me(m.get("from") or {}) and (m.get("message") or "").strip() == r["message"] for m in read(v["id"]))
                        if st["arrived_check"]:
                            break
                    if not st["arrived_check"]:
                        raise c.GraphError("sent, but the message did not show in the conversation; stopped for this run")
        st.pop("error", None)
    except c.GraphError as e:
        st["error"] = clean(e)
    if st != before and (st["sent"] or st.get("error") or before):
        c.save("state/auto_reply.json", st)
    c.log("auto reply: sent", sent, "| total", st["sent"], "| problem" if st.get("error") else "| ok")


if __name__ == "__main__":
    main()
