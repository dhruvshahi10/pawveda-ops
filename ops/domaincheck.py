"""Link health for everything that sends people off Instagram (overnight pass 7, 7 Dec 2026).

Writes state/links.json every day:
- waitlist: does https://dhruvshahi10.github.io/pawveda-ops/ load?
- join: does join.pawveda.in have a DNS record, and does it point at GitHub Pages?
- apex: what does https://pawveda.in serve (on 7 Dec: a parked "/lander" page)?

Self-healing: GitHub Pages only serves a custom domain while docs/CNAME names it, and a CNAME file
for a domain with no DNS record breaks the github.io address too (28 Oct to 7 Dec). So docs/CNAME
is restored automatically the first day join.pawveda.in resolves to GitHub Pages; until then the
github.io address stays the waitlist.
"""
import json
import os
import socket
import sys

sys.path.insert(0, os.path.dirname(__file__))
from common import log, now, path, save  # noqa: E402

import requests

GH_PAGES = {"185.199.108.153", "185.199.109.153", "185.199.110.153", "185.199.111.153"}
WAITLIST = "https://dhruvshahi10.github.io/pawveda-ops/"


def resolve(host):
    try:
        return sorted({a[4][0] for a in socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)})
    except Exception:
        return []


def fetch(url):
    try:
        r = requests.get(url, timeout=20, allow_redirects=True)
        lander = "/lander" in r.text[:400]
        return {"status": r.status_code, "final_url": r.url, "parked": lander}
    except Exception as err:
        return {"status": None, "error": str(err)[:120]}


def main():
    join_ips = resolve("join.pawveda.in")
    out = {
        "checked_at": now().isoformat(),
        "waitlist": fetch(WAITLIST),
        "join": {"ips": join_ips, "points_at_github_pages": bool(join_ips) and set(join_ips) <= GH_PAGES},
        "apex": fetch("https://pawveda.in"),
    }
    cname = path("docs", "CNAME")
    if out["join"]["points_at_github_pages"] and not os.path.exists(cname):
        open(cname, "w").write("join.pawveda.in\n")
        out["cname_restored"] = True
        log("join.pawveda.in now points at GitHub Pages: docs/CNAME restored")
    out["waitlist_ok"] = out["waitlist"].get("status") == 200
    out["what_to_do"] = ("" if out["join"]["points_at_github_pages"] else
                         "join.pawveda.in has no DNS record pointing at GitHub Pages. At the pawveda.in registrar add "
                         "CNAME join -> dhruvshahi10.github.io. The house restores docs/CNAME the next day by itself.")
    save("state/links.json", out)
    log("links:", json.dumps({k: out[k] for k in ("waitlist_ok",)}), "join ips", join_ips)


if __name__ == "__main__":
    main()
