"""The DM counter, read-only (added 7 Dec 2026, overnight 10x, doc 50 pass 4).

The story show (`00`, 1 Dec; doc 47) runs on replies: the API cannot post stickers, so every story asks for a reply,
and a story reply arrives as a DM. Nothing read DMs, so no one knew whether the lane got any replies at all.

This repo is PUBLIC, so it must never hold a private message, a username or a message id. This script only counts:
how many conversations have a message from someone else newer than the last read. The count goes to
state/dm_status.json and the nightly scoreboard; Dhruv reads and answers DMs in the Instagram app (health ones with the
vet line, as `00` always-on rule 2 says). Nothing is ever sent from here. The one fixed reply to an advertised word
(1 Jan 2027) is ops/auto_reply.py, which runs right after the count.

If the token lacks the messaging permission, the read fails and the failure is recorded, so the gap is visible.
"""
from common import load, save, now, log, graph, GraphError, DRY, parse


def main():
    if DRY:
        log("DRY RUN: DM counter idle")
        return
    prev = load("state/dm_status.json", {})
    since = prev.get("read_at")
    status = {"read_at": now().isoformat()}
    try:
        me = graph("GET", "me", {"fields": "user_id"})
        my_id = str(me.get("user_id") or "")
        convs = graph("GET", "me/conversations", {"platform": "instagram", "fields": "id,updated_time", "limit": 25}).get("data", [])
    except GraphError as e:
        status.update({"ok": False, "error": str(e)[:200],
                       "meaning": "story replies and DMs cannot be counted: the token likely lacks instagram_business_manage_messages "
                                  "or 'Allow access to messages' is off in the app (doc 50, Dhruv list D6)"})
        save("state/dm_status.json", status)
        log("DM read failed:", e)
        return
    waiting = 0
    for c in convs:
        if since and c.get("updated_time") and parse(c["updated_time"].replace("+0000", "+00:00")) <= parse(since):
            continue
        try:
            msgs = graph("GET", f"{c['id']}/messages", {"fields": "from,created_time", "limit": 5}).get("data", [])
        except GraphError:
            continue
        if any(str((m.get("from") or {}).get("id") or "") != my_id for m in msgs):
            waiting += 1
    if prev.get("ok") is True and waiting == 0 and prev.get("conversations_read") == len(convs):
        log("DM counter: nothing new; state left as it is (no commit churn)")
        return
    status.update({"ok": True, "conversations_read": len(convs), "new_conversations_with_a_reply": waiting,
                   "total_since_7_dec": (prev.get("total_since_7_dec") or 0) + waiting,
                   "what_to_do": "open Instagram → Messages; answer the same day; health ones with the vet line"})
    save("state/dm_status.json", status)
    log("DM counter:", waiting, "conversation(s) with a new reply")


if __name__ == "__main__":
    try:
        main()
    finally:
        import auto_reply
        auto_reply.main()
