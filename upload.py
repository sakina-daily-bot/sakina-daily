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
    print("uploaded: https://www.youtube.com/shorts/" + str(vid))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
