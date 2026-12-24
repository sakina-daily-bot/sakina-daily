#!/usr/bin/env python3
"""Read-only 7-day health check for the Sakina channel.

Lists the channel's uploads from the last 7 days and prints one short block:
video id, title, published date, privacyStatus, uploadStatus, regionRestriction.
It never changes a video's settings.

Needs env: YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN
"""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

import requests

TOKEN_URL = "https://oauth2.googleapis.com/token"
SEARCH_URL = ("https://www.googleapis.com/youtube/v3/search"
              "?part=snippet&forMine=true&type=video&order=date&maxResults=50")
VIDEOS_URL = "https://www.googleapis.com/youtube/v3/videos?part=snippet,status,contentDetails&id="
DAYS = 7
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out", "health.txt")


def access_token():
    r = requests.post(TOKEN_URL, data={
        "client_id": os.environ["YT_CLIENT_ID"],
        "client_secret": os.environ["YT_CLIENT_SECRET"],
        "refresh_token": os.environ["YT_REFRESH_TOKEN"],
        "grant_type": "refresh_token",
    }, timeout=60)
    r.raise_for_status()
    return r.json()["access_token"]


def build_block():
    tok = access_token()
    h = {"Authorization": f"Bearer {tok}"}
    now = datetime.now(timezone.utc)
    since = now - timedelta(days=DAYS)

    r = requests.get(SEARCH_URL, headers=h, timeout=60)
    r.raise_for_status()
    ids = [i["id"]["videoId"] for i in r.json().get("items", [])
           if i.get("id", {}).get("videoId")]
    current_id_path = os.path.join(os.path.dirname(OUT), "current_video_id.txt")
    try:
        with open(current_id_path, encoding="utf-8") as f:
            current_id = f.read().strip()
    except FileNotFoundError:
        current_id = ""
    if current_id and current_id not in ids:
        ids.insert(0, current_id)
    if not ids:
        return [f"Sakina {DAYS}-day health ({since:%Y-%m-%d} to {now:%Y-%m-%d}): "
                "no uploads found - the API returned an empty list."]

    r = requests.get(VIDEOS_URL + ",".join(ids), headers=h, timeout=60)
    r.raise_for_status()
    items = r.json().get("items", [])

    rows, problems = [], []
    for it in items:
        sn, st, cd = it["snippet"], it["status"], it["contentDetails"]
        pub = datetime.fromisoformat(sn["publishedAt"].replace("Z", "+00:00"))
        if pub < since:
            continue
        privacy = st.get("privacyStatus", "not returned")
        upload = st.get("uploadStatus", "not returned")
        rr = cd.get("regionRestriction")
        if rr is None:
            region = "not returned (means unrestricted)"
        elif rr.get("blocked"):
            region = "blocked in " + ",".join(rr["blocked"][:5]) + ("..." if len(rr["blocked"]) > 5 else "")
        elif rr.get("allowed"):
            region = "allowed only in " + ",".join(rr["allowed"][:5]) + ("..." if len(rr["allowed"]) > 5 else "")
        else:
            region = "restriction object with no blocked/allowed list"
        rows.append(f"  {it['id']}  {pub:%Y-%m-%d %H:%M}Z  privacy={privacy}  "
                    f"upload={upload}  region={region}\n      {sn['title']}")
        if privacy != "public":
            problems.append(f"{it['id']} is {privacy}")
        if upload != "processed":
            problems.append(f"{it['id']} upload status is {upload}")
        if rr is not None:
            problems.append(f"{it['id']} has a region restriction")

    head = (f"Sakina {DAYS}-day health ({since:%Y-%m-%d} to {now:%Y-%m-%d}): "
            f"{len(rows)} video(s)")
    if problems:
        verdict = "ATTENTION: " + "; ".join(problems)
    else:
        verdict = "all public, all processed, no region restrictions"
    return [head, *rows, "  verdict: " + verdict]


def main():
    try:
        lines = build_block()
    except Exception as e:                     # never fail the daily run over this
        lines = [f"Sakina 7-day health: could not run - {type(e).__name__}: {e}"]
    block = "\n".join(lines)
    print(block)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(block + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
