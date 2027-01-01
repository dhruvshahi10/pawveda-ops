"""Exit 0 while a rule in queue/auto_reply.json is active, 1 otherwise. Standard library only: the slot waiter runs it."""
import datetime as dt, json, os, sys
try:
    with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "queue/auto_reply.json"), encoding="utf-8") as f:
        rules = json.load(f).values()
    t = dt.datetime.now(dt.timezone.utc)
    on = any(r.get("active") and dt.datetime.fromisoformat(r["from"]) <= t <= dt.datetime.fromisoformat(r["until"]) for r in rules)
except Exception:
    on = False
sys.exit(0 if on else 1)
