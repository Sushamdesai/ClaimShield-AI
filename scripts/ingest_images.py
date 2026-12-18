"""Refresh the openly licensed, labeled still-image evaluation set from Wikimedia Commons."""
import hashlib
import html
import io
import json
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image, ImageOps

OUT = Path(__file__).resolve().parents[1] / "datasets" / "images"
FILES = {
    "scratch": "Silver car door shows signs of wear and tear during restoration work in an auto shop.jpg",
    "dent": "Škoda Roomster Blue Dented.jpg",
    "broken-bumper": "Jetta Mk. IV Bumper Damage.jpg",
    "windshield-damage": "2015-01-29 08 11 14 A cracked windshield in Elko, Nevada.JPG",
    "side-impact": "V06445P040.jpg",
    "rear-impact": "Rear End Tesla Model X Collision Damage Repair.jpg",
    "water-damage": "Ceiling sheetrock damaged by water so paint was peeling.jpg",
}
UA = {"User-Agent": "ClaimShieldDatasetTool/1.0 (local insurance education project)"}


def fetch(url):
    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as response:
                return response.read()
        except OSError:
            if attempt == 3:
                raise
            time.sleep(3 * (attempt + 1))


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    url = "https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode({
        "action": "query", "format": "json", "prop": "imageinfo", "iiprop": "url|extmetadata",
        "titles": "|".join("File:" + title for title in FILES.values()), "iiurlwidth": 960})
    pages = json.loads(fetch(url))["query"]["pages"].values()
    by_title = {page["title"][5:]: page["imageinfo"][0] for page in pages}
    manifest = []
    for category, title in FILES.items():
        info = by_title[title]
        metadata = info["extmetadata"]
        license_id = metadata["LicenseShortName"]["value"]
        if not (license_id.startswith(("CC BY ", "CC BY-SA ", "CC0", "Public domain"))):
            raise ValueError(f"Unexpected license for {title}: {license_id}")
        try:
            raw = fetch(info.get("thumburl", info["url"]))
        except OSError:
            raw = fetch(info["url"])
        with Image.open(io.BytesIO(raw)) as image:
            image = ImageOps.exif_transpose(image).convert("RGB")
            image.thumbnail((900, 900))
            dest = OUT / f"{category}.jpg"
            image.save(dest, "JPEG", quality=86, optimize=True)
        clean = lambda s: html.unescape(re.sub("<[^>]*>", "", s)).strip()
        manifest.append({"file": dest.name, "label": category, "title": title,
                         "author": clean(metadata.get("Artist", {}).get("value", "")),
                         "license": license_id, "license_url": metadata.get("LicenseUrl", {}).get("value"),
                         "source": info["descriptionurl"], "modifications": "Resized, metadata removed and recompressed.",
                         "sha256": hashlib.sha256(dest.read_bytes()).hexdigest()})
        print(category, dest.stat().st_size, flush=True)
    (OUT / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
