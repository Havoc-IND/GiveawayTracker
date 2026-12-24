import json
import os
import re
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

API_KEY = os.environ.get("YOUTUBE_API_KEY", "").strip()
OUTPUT_FILE = "giveaways.json"

SEARCH_QUERIES = [
    '"giveaway" (monitor OR controller OR keyboard OR mouse OR phone) (global OR worldwide OR india)',
    '"gleam.io" (gaming OR tech) giveaway hardware',
]

# Drop video games, digital codes, and obvious non-India locks
EXCLUDE_KEYWORDS = [
    "steam key", "game key", "ps5 code", "xbox code", "dlc", "vbucks",
    "gift card", "us only", "usa only", "canada only", "uk only", "eu only",
    "north america only", "europe only", "australia only"
]

HARDWARE_KEYWORDS = [
    "monitor", "phone", "smartphone", "controller", "gamepad", "keyboard",
    "mouse", "headset", "headphone", "iem", "earbud", "gpu", "graphics card",
    "laptop", "pc", "chair", "mic", "microphone", "desk", "mousepad", "oled"
]

GLEAM_REGEX = re.compile(r"https?://(?:www\.)?gleam\.io/[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)?")


def yt_get(endpoint, params):
    params["key"] = API_KEY
    url = f"https://www.googleapis.com/youtube/v3/{endpoint}?{urllib.parse.urlencode(params)}"
    with urllib.request.urlopen(url, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def normalize_url(url):
    return url.split("?")[0].rstrip("/").lower()


def load_existing():
    if os.path.exists(OUTPUT_FILE):
        try:
            with open(OUTPUT_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"lastUpdated": "", "items": []}


def fetch_new_items():
    if not API_KEY:
        print("YOUTUBE_API_KEY is missing. Skipping fetch.")
        return []

    published_after = (datetime.now(timezone.utc) - timedelta(days=14)).strftime("%Y-%m-%dT%H:%M:%SZ")
    video_ids = set()

    for query in SEARCH_QUERIES:
        data = yt_get("search", {
            "part": "id",
            "q": query,
            "type": "video",
            "order": "date",
            "maxResults": 15,
            "publishedAfter": published_after,
        })
        for item in data.get("items", []):
            vid = item.get("id", {}).get("videoId")
            if vid:
                video_ids.add(vid)

    if not video_ids:
        return []

    details = yt_get("videos", {
        "part": "snippet",
        "id": ",".join(list(video_ids)[:50]),
    })

    results = []
    for video in details.get("items", []):
        vid = video["id"]
        snippet = video.get("snippet", {})
        title = snippet.get("title", "")
        desc = snippet.get("description", "")
        channel = snippet.get("channelTitle", "YouTube")
        published = snippet.get("publishedAt", "")[:10]
        combined = f"{title} {desc}".lower()

        # Must mention giveaway + hardware, and not match excluded terms
        if "giveaway" not in combined:
            continue
        if not any(hw in combined for hw in HARDWARE_KEYWORDS):
            continue
        if any(bad in combined for bad in EXCLUDE_KEYWORDS):
            continue

        gleam_matches = GLEAM_REGEX.findall(desc)
        if gleam_matches:
            entry_url = gleam_matches[0]
            source = "Gleam"
        else:
            entry_url = f"https://www.youtube.com/watch?v={vid}"
            source = "YouTube"

        if "india" in combined:
            eligibility = "India"
        elif any(w in combined for w in ["worldwide", "global", "international"]):
            eligibility = "Worldwide"
        else:
            eligibility = "Check"

        results.append({
            "title": title[:110],
            "source": source,
            "eligibility": eligibility,
            "category": "Tech & Gaming",
            "url": entry_url,
            "creator": channel,
            "addedAt": published,
        })

    return results


def main():
    existing = load_existing()
    seen = {normalize_url(item["url"]) for item in existing.get("items", []) if item.get("url")}
    new_items = fetch_new_items()

    merged = list(existing.get("items", []))
    added_count = 0
    for item in new_items:
        norm = normalize_url(item["url"])
        if norm not in seen:
            merged.insert(0, item)
            seen.add(norm)
            added_count += 1

    # Keep the latest 100 items so the file stays fast and light
    merged = merged[:100]
    payload = {
        "lastUpdated": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "items": merged,
    }

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)

    print(f"Done. Added {added_count} new giveaways (total: {len(merged)}).")


if __name__ == "__main__":
    main()
