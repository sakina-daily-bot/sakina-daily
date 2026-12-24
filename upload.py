#!/usr/bin/env python3
"""Upload a video to the Sakina YouTube channel via the free YouTube Data API.

Needs env: YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN
(the refresh token comes from a one-time OAuth consent for the Google
account that owns the channel, scope: youtube.upload).
Usage: python upload.py out/short.mp4 out/meta.json
"""
import json
import os
import sys
from datetime import datetime, timezone

import requests

TOKEN_URL = "https://oauth2.googleapis.com/token"
UPLOAD_URL = ("https://www.googleapis.com/upload/youtube/v3/videos"
              "?uploadType=resumable&part=snippet,status")


def access_token():
    r = requests.post(TOKEN_URL, data={
        "client_id": os.environ["YT_CLIENT_ID"],
        "client_secret": os.environ["YT_CLIENT_SECRET"],
        "refresh_token": os.environ["YT_REFRESH_TOKEN"],
        "grant_type": "refresh_token",
    }, timeout=60)
    r.raise_for_status()
    return r.json()["access_token"]


CHANNELS_URL = "https://www.googleapis.com/youtube/v3/channels?part=snippet&mine=true"
EXPECTED_CHANNEL_ID = "UCitHC4FTu-wXFSffxCcn6Mg"  # سكينة - immutable channel ID
EXPECTED_CHANNEL = "سكينة"  # secondary check only


def verify_channel(token):
    """Refuse to upload unless the token really belongs to the Sakina channel."""
    r = requests.get(CHANNELS_URL, headers={"Authorization": f"Bearer {token}"}, timeout=60)
    r.raise_for_status()
    items = r.json().get("items") or []
    if not items:
        raise SystemExit("No YouTube channel on this token - aborting, nothing uploaded.")
    chan_id = items[0]["id"]
    title = items[0]["snippet"]["title"]
    print("token channel:", title, chan_id)
    # The channel ID never changes, even if the channel is renamed, so this is
    # the check that actually matters. The title check is a second safety net.
    if chan_id != EXPECTED_CHANNEL_ID:
        raise SystemExit(
            f"Wrong channel id '{chan_id}' ({title}) - aborting, nothing uploaded.")
    if EXPECTED_CHANNEL not in title:
        print(f"note: channel title is '{title}', not '{EXPECTED_CHANNEL}' - continuing on id match")


SEARCH_URL = ("https://www.googleapis.com/youtube/v3/search"
              "?part=snippet&forMine=true&type=video&order=date&maxResults=5")
VIDEOS_URL = "https://www.googleapis.com/youtube/v3/videos?part=snippet&id="
OUR_MARKER = "\U0001F4D6 \u0633\u0648\u0631\u0629"   # "📖 سورة" - every pipeline video cites the surah
SAME_DAY_HOURS = 8          # one of ours this recent means today is already done


def published_recently(token):
    """Return the ID of a matching pipeline video from the last 8 hours."""
    h = {"Authorization": f"Bearer {token}"}
    r = requests.get(SEARCH_URL, headers=h, timeout=60)
    r.raise_for_status()
    ids = [i["id"]["videoId"] for i in r.json().get("items", [])
           if i.get("id", {}).get("videoId")]
    if not ids:
        return None
    r = requests.get(VIDEOS_URL + ",".join(ids), headers=h, timeout=60)
    r.raise_for_status()
    now = datetime.now(timezone.utc)
    for it in r.json().get("items", []):
        pub = datetime.fromisoformat(it["snippet"]["publishedAt"].replace("Z", "+00:00"))
        age_h = (now - pub).total_seconds() / 3600
        if age_h < SAME_DAY_HOURS and OUR_MARKER in it["snippet"]["description"]:
            print(f"already published {age_h:.1f}h ago ({it['id']}) - "
                  "today is done, nothing uploaded")
            return it["id"]
    return None


def write_current_video_id(meta_path, video_id):
    if not video_id:
        return
    out_dir = os.path.dirname(meta_path) or "."
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "current_video_id.txt"), "w", encoding="utf-8") as f:
        f.write(video_id + "\n")

def main(video_path, meta_path):
    meta = json.load(open(meta_path))
    body = {
        "snippet": {
            "title": meta["title"],
            "description": meta["description"],
            "tags": meta.get("tags", []),
            "categoryId": meta.get("categoryId", "27"),
        },
        "status": {
            "privacyStatus": "public",
            "selfDeclaredMadeForKids": False,
        },
    }
    token = access_token()
    verify_channel(token)
    recent_id = published_recently(token)
    if recent_id:
        write_current_video_id(meta_path, recent_id)
        return
    h = {"Authorization": f"Bearer {token}",
         "Content-Type": "application/json; charset=UTF-8",
         "X-Upload-Content-Type": "video/mp4",
         "X-Upload-Content-Length": str(os.path.getsize(video_path))}
    r = requests.post(UPLOAD_URL, headers=h, json=body, timeout=60)
    r.raise_for_status()
    upload_url = r.headers["Location"]
    with open(video_path, "rb") as f:
        r2 = requests.put(upload_url, data=f,
                          headers={"Content-Type": "video/mp4"}, timeout=900)
    r2.raise_for_status()
    vid = r2.json().get("id")
    write_current_video_id(meta_path, vid)
    print("uploaded: https://www.youtube.com/shorts/" + str(vid))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
