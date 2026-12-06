"""The comment desk. Runs every 5 minutes after the publisher.

For every new comment on PawVeda's recent posts:
  - health, food-safety, medicine, dosage or emergency  -> never answered here; held for Dhruv with a draft
  - spam, links, self-promotion, abuse                  -> ignored (logged)
  - everything else (thanks, praise, "which dog", simple questions about PawVeda) -> answered in voice
A keyword screen runs BEFORE the model, so a health question is held even if the model would answer it.
Replies Dhruv approves in the Review Room arrive in queue/outbox.json and are sent from here.
"""
import json, os, re
import requests
from common import load, save, now, log, graph, GraphError, IG_ID, DRY, parse

KEY = os.environ.get("ANTHROPIC_API_KEY", "").strip()
MODEL = os.environ.get("REPLY_MODEL", "claude-haiku-5-5")
MAX_REPLIES_PER_RUN = 15
LOOKBACK_POSTS = 30

HEALTH = re.compile(r"""\b(vomit\w*|puk\w*|diarr\w*|loose\s*motion\w*|blood\w*|bleed\w*|letharg\w*|seiz\w*|
 collaps\w*|breath\w*|panting|limp\w*|swell\w*|swollen|fever|temperature|sick|ill(ness)?|pain|hurt\w*|injur\w*|wound|
 itch\w*|rash|tick(s)?|flea(s)?|worm\w*|infect\w*|lump|tumou?r|cancer|vaccin\w*|rabies|parvo|distemper|lepto\w*|
 medicine|medic\w*|tablet|pill|dose|dosage|mg\b|syrup|paracetamol|crocin|dolo|combiflam|ibuprofen|antibiotic\w*|
 vet\b|vets\b|doctor|emergenc\w*|poison\w*|toxic|ate\b|eaten|swallow\w*|chocolate|grape\w*|kishmish|raisin\w*|onion\w*|
 garlic|xylitol|laddoo|ladoo|mithai|milk|dahi|curd|roti|chapati|rice|bone(s)?|food|diet|not\s+eating|won'?t\s+eat|
 pregnan\w*|heat|neuter\w*|spay\w*|scared|panic\w*|anxi\w*|shak\w*|trembl\w*|hiding|cracker\w*|firework\w*|
 bimar|beemar|ulti|dast|khoon|dawai|dawa|bukhar|khana\s+nahi)\b""", re.I | re.X)
LINKY = re.compile(r"(https?://|www\.|\.com\b|dm\s+(me|us)\s+for|promo|followers|collab\s+with\s+us)", re.I)
BANNED_OUT = re.compile(r"\b(owner|fur\s*baby|pawsome|paw-some|unleash|revolutionary|game-?changing|cutting-edge|seamless|"
                        r"diagnos\w*|cure\w*|treat(ment)?|prescri\w*|guarantee\w*|dose|dosage|mg)\b", re.I)

SYSTEM = """You answer Instagram comments for PawVeda, pet health intelligence for Indian dog and cat parents.
Voice: a knowledgeable friend texting another friend. Calm, warm, specific, brief. Indian by default; Hindi only where it is the
natural word. The pet is the protagonist. Never say: owner (say pet parent), fur baby, pawsome, unleash, revolutionary,
game-changing, cutting-edge, seamless, diagnosis, cure, treatment, prescribe, guarantee. No hashtags. No links. At most one
emoji and only if it carries meaning. Never more than two short sentences. Never invent a fact about PawVeda: if asked
about features, pricing, launch dates or availability, say the team will share it here and on the profile, nothing more.
Never give health, food-safety, medicine or emergency advice of any kind.

Decide one action:
- "reply": thanks, praise, greetings, tagging a friend, "which dog is this", reactions, simple non-health questions.
- "hold": ANY mention of symptoms, illness, injury, behaviour worries, food a pet ate or might eat, medicine, dosage,
  vets, emergencies, or anything you are unsure about. Also complaints, partnership or press requests.
- "ignore": spam, links, self-promotion, abuse, bots.
For "hold" on a health topic, still write a draft for a human to approve: warm, no advice, and end with the substance of
"PawVeda helps you decide when to see a vet. It doesn't replace one. If this is happening right now, a vet is the right call."
Return only JSON: {"action": "reply"|"hold"|"ignore", "category": "<one or two words>", "reply": "<text or empty>"}"""


def ask_model(comment, post_caption):
    if not KEY:
        return None
    body = {"model": MODEL, "max_tokens": 300, "system": SYSTEM,
            "messages": [{"role": "user", "content": f"Post caption (first lines): {post_caption[:400]}\n\nComment by a viewer: {comment}"}]}
    try:
        r = requests.post("https://api.anthropic.com/v1/messages", json=body, timeout=60,
                          headers={"x-api-key": KEY, "anthropic-version": "2023-06-01", "content-type": "application/json"})
        r.raise_for_status()
        text = "".join(b.get("text", "") for b in r.json().get("content", []))
        m = re.search(r"\{.*\}", text, re.S)
        return json.loads(m.group(0)) if m else None
    except (requests.RequestException, ValueError) as e:
        log("model call failed:", e)
        return None


def safe_reply(text):
    if not text or len(text) > 280 or BANNED_OUT.search(text) or LINKY.search(text) or "#" in text:
        return False
    emoji = sum(1 for ch in text if ord(ch) > 0x2600)
    return emoji <= 1


def dm_keyword(text):
    """A comment that is just a keyword we advertised (e.g. "ROOM", "room please") gets a private reply.
    Keywords, their message and their active dates live in queue/dm_keywords.json (sprint doc 32 §5).
    Only short comments match, so a real question that happens to contain the word still goes to the model."""
    words = re.sub(r"[^\w\s]", " ", text).upper().split()
    if not words or len(words) > 3:
        return None
    today = now().date().isoformat()
    for key, kw in (load("queue/dm_keywords.json", {}) or {}).items():
        if kw.get("active") and kw.get("from", "") <= today <= kw.get("until", "9999") and key.upper() in words:
            return dict(kw, key=key)
    return None


def send_keyword_dm(cid, kw, state, entry):
    """Instagram private reply: one DM to the commenter, tied to their comment. Needs the
    instagram_business_manage_messages permission on the token. Returns False if it could not send."""
    try:
        graph("POST", f"{IG_ID}/messages", json_body={"recipient": {"comment_id": cid}, "message": {"text": kw["message"]}})
    except GraphError as e:
        log("keyword DM failed", cid, e)
        return False
    state["seen"][cid] = "dm-sent"
    state.setdefault("dms", {})[cid] = {"keyword": kw["key"], "at": now().isoformat(), "username": entry.get("username")}
    try:
        graph("POST", f"{cid}/replies", json_body={"message": kw.get("public_reply", "Sent to your DMs.")})
    except GraphError as e:
        log("public 'sent' reply failed (DM went out)", cid, e)
    log("keyword DM sent", cid, kw["key"])
    return True


def send_outbox(state):
    outbox = load("queue/outbox.json", [])
    # a held comment that was itself a reply (under our first comment) is answered under the top-level comment, by name
    where = {h.get("comment_id"): h for h in load("state/held.json", [])}
    sent_any = False
    for item in outbox:
        if item.get("sent_at") or not item.get("message") or not item.get("comment_id"):
            continue
        h = where.get(item["comment_id"], {})
        if h.get("channel") == "dm":
            item["error"] = "a DM: reply from the Instagram app (the API cannot send it yet)"
            continue
        target = h.get("reply_to") or item["comment_id"]
        message = item["message"]
        if h.get("under_our_question") and h.get("username") and not message.startswith("@"):
            message = f"@{h['username']} {message}"
        try:
            r = graph("POST", f"{target}/replies", json_body={"message": message})
            item["sent_at"] = now().isoformat()
            item["reply_id"] = r.get("id")
            state["replied"][item["comment_id"]] = {"by": "dhruv-approved", "at": item["sent_at"], "text": item["message"]}
            sent_any = True
            log("sent approved reply to", item["comment_id"])
        except GraphError as e:
            item["error"] = str(e)[:200]
            log("outbox send failed", item["comment_id"], e)
    if sent_any or any(i.get("error") for i in outbox):
        save("queue/outbox.json", outbox)


def main():
    if DRY:
        log("DRY RUN: comment desk idle (no IG_TOKEN)")
        return
    state = load("state/comments.json", {"seen": {}, "replied": {}})
    held = load("state/held.json", [])
    me = graph("GET", "me", {"fields": "user_id,username"})
    my_name = (me.get("username") or "").lower()

    send_outbox(state)

    media = graph("GET", f"{IG_ID}/media", {"fields": "id,caption,permalink,timestamp", "limit": LOOKBACK_POSTS}).get("data", [])
    replies_sent = 0
    for m in media:
        try:
            cs = graph("GET", f"{m['id']}/comments",
                       {"fields": "id,text,username,timestamp,replies{id,username,text,timestamp}", "limit": 50}).get("data", [])
        except GraphError as e:
            log("comments read failed", m["id"], e)
            continue
        # Fixed 7 Dec 2026 (overnight 10x, doc 50 pass 4): the publisher's own first comment asks a question, and people
        # answer it as a reply under that comment. The old loop skipped our own comment and everything under it, so every
        # answer to our question went unseen: never replied to, and a health reply there never held for Dhruv.
        items = []
        for c in cs:
            own_top = (c.get("username") or "").lower() == my_name
            thread = (c.get("replies") or {}).get("data", [])
            if own_top:
                for r in thread:
                    if (r.get("username") or "").lower() == my_name:
                        continue
                    later_ours = [x for x in thread if (x.get("username") or "").lower() == my_name
                                  and (x.get("timestamp") or "") > (r.get("timestamp") or "")
                                  and ("@" + (r.get("username") or "").lower()) in (x.get("text") or "").lower()]
                    items.append({"c": r, "parent": c["id"], "mention": True, "ours": later_ours})
            else:
                ours = [r for r in thread if (r.get("username") or "").lower() == my_name]
                items.append({"c": c, "parent": c["id"], "mention": False, "ours": ours})
        for it in items:
            c = it["c"]
            cid = c["id"]
            if cid in state["seen"]:
                continue
            text = c.get("text") or ""
            entry = {"comment_id": cid, "media_id": m["id"], "permalink": m.get("permalink"), "username": c.get("username"),
                     "text": text, "at": c.get("timestamp"), "reply_to": it["parent"],
                     "under_our_question": it["mention"]}
            if it["ours"]:
                state["seen"][cid] = "already-replied"
                continue
            if LINKY.search(text):
                state["seen"][cid] = "ignored-link"
                continue
            kw = dm_keyword(text)
            if kw and not HEALTH.search(text):
                if send_keyword_dm(cid, kw, state, entry):
                    continue
                entry.update({"category": "dm-failed", "status": "held",
                              "draft": "Asked for the " + kw["name"] + " by keyword; the private reply failed. Send it by hand."})
                held.append(entry)
                state["seen"][cid] = "held"
                continue
            health = bool(HEALTH.search(text))
            # a late answer to a weeks-old comment reads as a bot: older than 7 days is logged, not answered (health still held)
            try:
                stale = (now() - parse(c.get("timestamp") or "")).days > 7
            except Exception:
                stale = False
            if stale and not health:
                state["seen"][cid] = "stale"
                continue
            decision = ask_model(text, m.get("caption") or "")
            if health or not decision or decision.get("action") == "hold":
                entry["draft"] = (decision or {}).get("reply", "")
                entry["category"] = "health" if health else (decision or {}).get("category", "unsure")
                entry["status"] = "held"
                held.append(entry)
                state["seen"][cid] = "held"
                log("held for Dhruv:", cid, entry["category"])
                continue
            if decision.get("action") == "ignore":
                state["seen"][cid] = "ignored"
                continue
            reply = (decision.get("reply") or "").strip()
            if not safe_reply(reply) or replies_sent >= MAX_REPLIES_PER_RUN:
                entry.update({"draft": reply, "category": "failed-guardrail" if replies_sent < MAX_REPLIES_PER_RUN else "rate-cap", "status": "held"})
                held.append(entry)
                state["seen"][cid] = "held"
                continue
            # Instagram threads are one level deep: an answer to a reply goes under the top-level comment, addressed by name
            message = (f"@{c.get('username')} " if it["mention"] and c.get("username") else "") + reply
            try:
                r = graph("POST", f"{it['parent']}/replies", json_body={"message": message})
                state["seen"][cid] = "replied"
                state["replied"][cid] = {"by": "auto", "at": now().isoformat(), "text": message, "reply_id": r.get("id"), "comment": text}
                replies_sent += 1
                log("auto-replied", cid)
            except GraphError as e:
                log("reply failed", cid, e)
    save("state/comments.json", state)
    save("state/held.json", held)


if __name__ == "__main__":
    main()
