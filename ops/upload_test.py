"""One-off check (30 Nov 2026) that Instagram accepts a video sent straight from the repo, before
pawveda-ops goes private. Makes a reel container, uploads the file, waits until Instagram has
processed it, and stops. It never publishes; the unused container expires on its own after 24 h."""
import sys
from common import graph, upload_video, IG_ID, log
from publish import wait_ready

rel = sys.argv[1]
cid = graph("POST", f"{IG_ID}/media", json_body={"media_type": "REELS", "upload_type": "resumable",
            "caption": "upload test, not published", "is_ai_generated": True})["id"]
log("container made")
log("upload:", upload_video(cid, rel))
wait_ready(cid, "test reel")
log("UPLOAD TEST PASSED: processed, not published")
