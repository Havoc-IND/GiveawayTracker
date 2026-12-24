import html
import json
import os
import re
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher

API_KEY = os.environ.get("YOUTUBE_API_KEY", "").strip()
OUTPUT_FILE = "giveaways.json"

SEARCH_QUERIES = [
    "tech giveaway worldwide OR global OR india",
    "gaming gear giveaway monitor OR controller OR keyboard OR mouse",
    "gleam.io giveaway pc OR phone OR headset OR mouse",
]

# (Source label, feed URL, default eligibility when feed/query already filters by region)
RSS_FEEDS = [
    ("GiveawayBase", "https://giveawaybase.com/category/india/feed/", "India"),
    ("GiveawayBase", "https://giveawaybase.com/category/technology/feed/", "Check"),
    ("GiveawayBase", "https://giveawaybase.com/category/pc/feed/", "Check"),
    ("Gleam", "https://news.google.com/rss/search?q=site:gleam.io+(giveaway)+(worldwide+OR+global+OR+india)&hl=en-IN&gl=IN&ceid=IN:en", "Worldwide"),
    ("SweepWidget", "https://news.google.com/rss/search?q=site:sweepwidget.com+(giveaway)+(worldwide+OR+global+OR+india)&hl=en-IN&gl=IN&ceid=IN:en", "Worldwide"),
    ("KingSumo", "https://news.google.com/rss/search?q=site:kingsumo.com+(giveaway)+(worldwide+OR+global+OR+india)&hl=en-IN&gl=IN&ceid=IN:en", "Worldwide"),
]

EXCLUDE_KEYWORDS = [
    "steam key", "game key", "ps5 code", "xbox code", "dlc", "vbucks",
    "gift card", "us only", "usa only", "canada only", "uk only", "eu only",
    "europe & germany", "europe, germany", "germany only", "uk & europe",
    "uk & ireland", "us & canada", "north america only", "europe only",
    "australia only", "europe & switzerland", "europe, belgium"
]

HARDWARE_KEYWORDS = [
    "monitor", "phone", "smartphone", "iphone", "samsung", "pixel", "oneplus",
    "controller", "gamepad", "keyboard", "mouse", "headset", "headphone",
    "iem", "earbud", "earphone", "audio", "gpu", "graphics card", "laptop",
    "pc", "gaming", "chair", "mic", "microphone", "desk", "mousepad", "oled",
    "ssd", "rtx", "amd", "nvidia", "hardware", "tablet", "kindle", "console",
    "switch", "ps5", "playstation", "xbox", "watch", "speaker", "tech", "gadget"
]

DIRECT_PLATFORM_PATTERNS = [
    ("Gleam", re.compile(r"https?://(?:www\.)?gleam\.io/[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)?")),
    ("SweepWidget", re.compile(r"https?://(?:www\.)?sweepwidget\.com/c/[A-Za-z0-9_-]+")),
    ("KingSumo", re.compile(r"https?://(?:www\.)?kingsumo\.com/giveaways/[A-Za-z0-9_-]+")),
    ("ViralSweep", re.compile(r"https?://(?:www\.)?viralsweep\.com/sweeps/full/[A-Za-z0-9_-]+")),
]

SOURCE_PRIORITY = {
    "Gleam": 4,
    "SweepWidget": 4,
    "KingSumo": 4,
    "ViralSweep": 4,
    "YouTube": 3,
    "GiveawayBase": 2,
    "Gleam/Directory": 2,
}

STOP_WORDS = {
    "giveaway", "win", "enter", "free", "official", "worldwide", "global",
    "international", "india", "sweepstakes", "contest", "raffle", "chance",
    "the", "and", "for", "with", "your", "new", "to", "a", "an", "in", "on",
    "2026", "2027", "dec", "december", "jan", "january", "christmas", "holiday",
}


def http_get(url):
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"}
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def yt_get(endpoint, params):
    params["key"] = API_KEY
    url = f"https://www.googleapis.com/youtube/v3/{endpoint}?{urllib.parse.urlencode(params)}"
    return json.loads(http_get(url))


def normalize_url(url):
    url = (url or "").split("?")[0].rstrip("/").lower()
    return re.sub(r"^https?://(?:www\.)?", "", url)


def clean_title_for_match(title):
    text = re.sub(r"[^a-z0-9\s]", " ", (title or "").lower())
    words = [w for w in text.split() if w not in STOP_WORDS and len(w) > 1]
    return " ".join(sorted(set(words)))


def is_duplicate(new_item, existing_item):
    if normalize_url(new_item.get("url", "")) == normalize_url(existing_item.get("url", "")):
        return True
    t1 = clean_title_for_match(new_item.get("title", ""))
    t2 = clean_title_for_match(existing_item.get("title", ""))
    if t1 and t2:
        if t1 == t2 or SequenceMatcher(None, t1, t2).ratio() >= 0.80:
            return True
    return False


def load_existing():
    if os.path.exists(OUTPUT_FILE):
        try:
            with open(OUTPUT_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"lastUpdated": "", "items": []}


def strip_tags(text):
    text = re.sub(r"<[^>]+>", " ", text or "")
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def extract_direct_platform(text):
    for label, pattern in DIRECT_PLATFORM_PATTERNS:
        match = pattern.search(text)
        if match:
            return label, match.group(0)
    return None, None


def fetch_rss_items():
    results = []
    for default_source, feed_url, default_elig in RSS_FEEDS:
        try:
            xml = http_get(feed_url)
        except Exception as e:
            print(f"[RSS ERROR] {default_source}: {e}")
            continue

        blocks = re.findall(r"<item>(.*?)</item>", xml, flags=re.S)
        kept = 0

        for block in blocks:
            title_m = re.search(r"<title>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</title>", block, flags=re.S)
            link_m = re.search(r"<link>(.*?)</link>", block, flags=re.S)
            desc_m = re.search(r"<description>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</description>", block, flags=re.S)

            if not title_m or not link_m:
                continue

            title = strip_tags(title_m.group(1))
            link = html.unescape(link_m.group(1).strip())
            desc = strip_tags(desc_m.group(1)) if desc_m else ""
            combined = f"{title} {desc}".lower()

            if any(bad in combined for bad in EXCLUDE_KEYWORDS):
                continue

            # Trust GiveawayBase India feed items unless explicitly excluded; others need a hardware match
            is_india_feed = default_elig == "India"
            if not is_india_feed and not any(hw in combined for hw in HARDWARE_KEYWORDS):
                continue

            if "india" in combined:
                eligibility = "India"
            elif any(w in combined for w in ["worldwide", "global", "international"]):
                eligibility = "Worldwide"
            elif default_elig in ("India", "Worldwide"):
                eligibility = default_elig
            else:
                continue

            platform_name, direct_url = extract_direct_platform(desc)
            entry_url = direct_url if direct_url else link
            source = platform_name if platform_name else default_source

            results.append({
                "title": title[:110],
                "source": source,
                "eligibility": eligibility,
                "category": "Tech & Gaming",
                "url": entry_url,
                "creator": default_source,
                "addedAt": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
            })
            kept += 1

        print(f"[RSS] {default_source} ({default_elig}): {len(blocks)} raw -> {kept} kept")

    return results


def fetch_youtube_items():
    if not API_KEY:
        print("[YouTube] YOUTUBE_API_KEY is missing. Skipping.")
        return []

    published_after = (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
    video_ids = set()

    for query in SEARCH_QUERIES:
        try:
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
        except Exception as e:
            print(f"[YouTube ERROR] {e}")

    if not video_ids:
        print("[YouTube] 0 video IDs returned.")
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

        if "giveaway" not in combined:
            continue
        if not any(hw in combined for hw in HARDWARE_KEYWORDS):
            continue
        if any(bad in combined for bad in EXCLUDE_KEYWORDS):
            continue

        platform_name, direct_url = extract_direct_platform(desc)
        entry_url = direct_url if direct_url else f"https://www.youtube.com/watch?v={vid}"
        source = platform_name if platform_name else "YouTube"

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

    print(f"[YouTube] {len(video_ids)} videos checked -> {len(results)} kept")
    return results


def main():
    existing = load_existing()
    merged = list(existing.get("items", []))
    new_items = fetch_rss_items() + fetch_youtube_items()

    added_count = 0
    upgraded_count = 0

    for item in new_items:
        match_idx = None
        for idx, saved in enumerate(merged):
            if is_duplicate(item, saved):
                match_idx = idx
                break

        if match_idx is None:
            merged.insert(0, item)
            added_count += 1
        else:
            old_prio = SOURCE_PRIORITY.get(merged[match_idx].get("source", ""), 1)
            new_prio = SOURCE_PRIORITY.get(item.get("source", ""), 1)
            if new_prio > old_prio:
                merged[match_idx]["url"] = item["url"]
                merged[match_idx]["source"] = item["source"]
                upgraded_count += 1

    merged = merged[:100]
    payload = {
        "lastUpdated": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "items": merged,
    }

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)

    print(f"Done. Added {added_count} new, upgraded {upgraded_count} links (total: {len(merged)}).")


if __name__ == "__main__":
    main()
