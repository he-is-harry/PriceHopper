"""Fetch grocery prices through a real Chrome browser over CDP.

This is the standard fetch engine for scripts/run_pipeline.py
(--engine cdp, the default). It launches Google Chrome headed, with
a persistent dedicated profile (out/chrome-profile/, your normal
profile is untouched), attaches Playwright over CDP, and then:

- Walmart: pins the session to one store via cookies, loads search
  pages, parses the embedded __NEXT_DATA__ JSON.
- No Frills: loads nofrills.ca once, then calls the PC Express API
  from inside the page (same recipe as the plain spider, but through
  the real browser session).
- Food Basics / T&T: loads the search page and reuses the existing
  spider DOM extractors on the rendered HTML.

Pages are fetched one at a time with a random 3-10s sleep between
requests. Output is one JSONL per store in --out-dir, in the same
shape as spider output, so Database/load_prices.py loads it as-is.

Standalone use:
    python scripts/cdp_fetch.py --stores walmart --query milk --pages 2
    python scripts/cdp_fetch.py --stores all --shard 0
"""

from __future__ import annotations

import argparse
import datetime
import json
import random
import re
import shutil
import subprocess
import sys
import time
import urllib.request
import uuid
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

SCRAPY_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRAPY_ROOT))

from ScrapyCrawlers.parsing import clean_image_url, clean_url, parse_price_info  # noqa: E402
from ScrapyCrawlers.store_config import (  # noqa: E402
    nofrills_store_id as env_nofrills_store_id,
)
from ScrapyCrawlers.store_config import (
    walmart_postal_code as env_walmart_postal_code,
)
from ScrapyCrawlers.store_config import (
    walmart_store_id as env_walmart_store_id,
)
from ScrapyCrawlers.spiders.foodbasics_spider import FoodBasicsSpider  # noqa: E402
from ScrapyCrawlers.spiders.nofrills_spider import API_KEY as PCX_API_KEY  # noqa: E402
from ScrapyCrawlers.spiders.nofrills_spider import API_URL as PCX_API_URL  # noqa: E402
from ScrapyCrawlers.spiders.nofrills_spider import NoFrillsSpider  # noqa: E402
from ScrapyCrawlers.spiders.tnt_spider import TntSpider  # noqa: E402

STORES = ["walmart", "nofrills", "foodbasics", "tnt"]
MAC_CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
_NEXT_DATA_RE = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)

WAIT_SELECTORS = {
    "walmart": 'div[data-testid="item-stack"]',
    "foodbasics": "div.tile-product, div.product-tile",
    "tnt": "li.product-item, div.product-card, main",
}
DOM_SPIDERS = {
    "foodbasics": FoodBasicsSpider,
    "tnt": TntSpider,
}


def resolve_shard(shard: str) -> str:
    if shard != "auto":
        return shard
    return str((datetime.date.today().weekday() + 1) % 7)


def search_url(store: str, query: str) -> str:
    if store == "walmart":
        return f"https://www.walmart.ca/search?{urlencode({'q': query})}"
    if store == "nofrills":
        return f"https://www.nofrills.ca/search?{urlencode({'search-bar': query})}"
    if store == "foodbasics":
        return f"https://www.foodbasics.ca/search?{urlencode({'searchTerm': query})}"
    return f"https://www.tntsupermarket.com/eng/search.html?{urlencode({'query': query})}"


def build_targets(store: str, query, mode: str, shard: str) -> list[tuple[str, str]]:
    """(label, listing_url) targets for one store, same seed/shard
    logic as BaseGrocerySpider.load_seeds."""
    if query:
        return [(query, search_url(store, query))]
    seeds_path = SCRAPY_ROOT / "seeds" / f"{store}.json"
    seeds = []
    if seeds_path.exists():
        seeds = json.loads(seeds_path.read_text(encoding="utf-8")).get("seeds", [])
    if mode == "discover" and shard != "all":
        try:
            target_shard = int(shard)
            seeds = [s for s in seeds if int(s.get("shard", 0)) == target_shard]
        except ValueError:
            pass
    if not seeds:
        seeds = [{"label": q, "url": search_url(store, q)} for q in ["milk", "eggs", "bread", "apples"]]
    return [(s.get("label", s["url"]), s["url"]) for s in seeds]


def with_page_param(url: str, page: int) -> str:
    parsed = urlparse(url)
    query = [(k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=True) if k != "page"]
    query.append(("page", str(page)))
    return urlunparse((parsed.scheme, parsed.netloc, parsed.path, "", urlencode(query), ""))


def parse_walmart_page(html: str, source_url: str) -> tuple[dict, list[dict]]:
    """Parse embedded __NEXT_DATA__ JSON -> (location dict, product rows)."""
    m = _NEXT_DATA_RE.search(html)
    if not m:
        return {}, []
    data = json.loads(m.group(1))
    page_props = data.get("props", {}).get("pageProps", {})
    initial = page_props.get("initialData", {}) or {}
    location = (initial.get("pageMetadata", {}) or {}).get("location", {}) or {}
    result = initial.get("searchResult", {}) or {}

    rows: list[dict] = []
    for stack in result.get("itemStacks") or []:
        for raw in stack.get("items") or []:
            name = (raw.get("name") or "").strip()
            price_info = raw.get("priceInfo") or {}
            price = raw.get("price")
            if not isinstance(price, (int, float)):
                current = price_info.get("currentPrice")
                price = current.get("price") if isinstance(current, dict) else current
            unit_raw = price_info.get("unitPrice")
            unit_text = unit_raw.get("priceString", "") if isinstance(unit_raw, dict) else (unit_raw or "")
            _, sci_price, sci_amt, sci_unit = parse_price_info("", unit_text)
            url = raw.get("canonicalUrl") or ""
            if url.startswith("/"):
                url = "https://www.walmart.ca" + url
            image = (raw.get("imageInfo") or {}).get("thumbnailUrl")
            if not name or not isinstance(price, (int, float)):
                continue
            rows.append({
                "name": name,
                "price": round(float(price), 2),
                "scientific_price": sci_price,
                "sci_unit_amount": sci_amt,
                "sci_unit": sci_unit,
                "company": "Walmart",
                "url": clean_url(url),
                "image": clean_image_url(image),
                "source_listing_url": clean_url(source_url),
            })
    return location, rows


def find_chrome(explicit=None) -> str:
    if explicit:
        return explicit
    if Path(MAC_CHROME).exists():
        return MAC_CHROME
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chrome"):
        found = shutil.which(name)
        if found:
            return found
    raise SystemExit("Google Chrome not found; pass --chrome /path/to/chrome")


def wait_for_cdp(port: int, timeout: float = 30.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"http://localhost:{port}/json/version", timeout=3) as resp:
                return resp.status == 200
        except Exception:
            time.sleep(1)
    return False


class PoliteBrowser:
    """One CDP page; sleeps a random 3-10s before every request
    except the very first one."""

    def __init__(self, page):
        self.page = page
        self.requests_made = 0

    def sleep_before_request(self):
        if self.requests_made:
            delay = random.uniform(3, 10)
            print(f"  sleeping {delay:.1f}s...")
            time.sleep(delay)
        self.requests_made += 1

    def goto(self, url: str, wait_selector: str | None = None):
        self.sleep_before_request()
        resp = self.page.goto(url, wait_until="domcontentloaded", timeout=60000)
        status = resp.status if resp else None
        if wait_selector:
            try:
                self.page.wait_for_selector(wait_selector, timeout=30000)
            except Exception:
                print(f"  ({url}: wait selector never appeared, status {status})")
        return status


def fetch_nofrills_in_page(browser_page, label, offset, store_id, polite: PoliteBrowser):
    """Call the PC Express API from inside the nofrills.ca page and
    parse tiles with the existing spider extractor."""
    polite.sleep_before_request()
    today = datetime.date.today().strftime("%d%m%Y")
    body = {
        "cart": {"cartId": str(uuid.uuid4())},
        "fulfillmentInfo": {"storeId": store_id, "pickupType": "STORE",
                            "offerType": "OG", "date": today, "timeSlot": None},
        "listingInfo": {"filters": {"search-bar": [label]}, "sort": {},
                        "pagination": {"from": offset}, "includeFiltersInResponse": False},
        "banner": "nofrills",
        "userData": {"domainUserId": str(uuid.uuid4()), "sessionId": str(uuid.uuid4())},
        "device": {"screenSize": 1358},
        "searchRelatedInfo": {"term": label,
                              "options": [{"name": "rmp.unifiedSearchVariant", "value": "Y"}]},
    }
    # XHR, not fetch: the PC Express API rejects the browser-default
    # "Accept-Language: en-US,en;q=0.9" (400), and fetch() cannot
    # override that forbidden header. The site's own JS uses XHR with
    # "Accept-Language: en" - verified live 2026-12-20.
    result = browser_page.evaluate(
        """async (cfg) => {
            return await new Promise((resolve) => {
                const x = new XMLHttpRequest();
                x.open('POST', cfg.url);
                for (const [k, v] of Object.entries(cfg.headers)) x.setRequestHeader(k, v);
                x.onload = () => resolve({status: x.status, text: x.responseText});
                x.onerror = () => resolve({status: 0, text: 'XHR error'});
                x.send(JSON.stringify(cfg.body));
            });
        }""",
        {
            "url": PCX_API_URL,
            "headers": {
                "Content-Type": "application/json", "Accept": "*/*",
                "Accept-Language": "en",
                "X-Apikey": PCX_API_KEY, "X-Application-Type": "Web",
                "X-Channel": "web", "X-Loblaw-Tenant-Id": "ONLINE_GROCERIES",
                "Business-User-Agent": "PCXWEB",
                "Site-Banner": "nofrills", "BaseSiteId": "nofrills",
            },
            "body": body,
        },
    )
    from scrapy.http import HtmlResponse

    resp = HtmlResponse(url=PCX_API_URL, body=result["text"].encode(), encoding="utf-8")
    spider = NoFrillsSpider(store_id=store_id)
    rows = [dict(item) for item in spider.extract_items_from_response(
        resp, listing_url=search_url("nofrills", label))]
    total = spider._api_total_results(resp)
    return result["status"], rows, total


def run_cdp_fetch(
    stores: list[str],
    targets_by_store: dict[str, list[tuple[str, str]]],
    max_pages: int,
    *,
    store_id: str | None = None,
    postal_code: str | None = None,
    nofrills_store_id: str | None = None,
    port: int = 9222,
    chrome: str | None = None,
    profile_dir: str | Path | None = None,
    attach_only: bool = False,
) -> dict[str, list[dict]]:
    from playwright.sync_api import sync_playwright

    # Explicit args win; otherwise env vars / ScrapyCrawlers/.env.
    store_id = store_id or env_walmart_store_id()
    postal_code = postal_code or env_walmart_postal_code()
    nofrills_store_id = nofrills_store_id or env_nofrills_store_id()
    profile_dir = Path(profile_dir or (SCRAPY_ROOT / "out" / "chrome-profile"))
    proc = None
    if not attach_only:
        profile_dir.mkdir(parents=True, exist_ok=True)
        proc = subprocess.Popen(
            [find_chrome(chrome), f"--remote-debugging-port={port}",
             f"--user-data-dir={profile_dir}", "--no-first-run",
             "--no-default-browser-check", "about:blank"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        print(f"launched Chrome pid={proc.pid} (profile: {profile_dir})")
    rows_by_store: dict[str, list[dict]] = {s: [] for s in stores}
    try:
        if not wait_for_cdp(port):
            raise RuntimeError(f"CDP endpoint on :{port} never came up")
        postal = (postal_code or "").replace(" ", "").upper()
        with sync_playwright() as p:
            browser = p.chromium.connect_over_cdp(f"http://localhost:{port}")
            ctx = browser.contexts[0]
            if "walmart" in stores and not store_id:
                print("WARNING: WALMART_STORE_ID not set (env or ScrapyCrawlers/.env); "
                      "Walmart prices will follow IP-based location")
            if "walmart" in stores and store_id:
                cookie_map = {
                    "defaultNearestStoreId": store_id,
                    "deliveryCatchment": store_id,
                    "assortmentStoreId": store_id,
                }
                if postal:
                    cookie_map["walmart.nearestPostalCode"] = postal
                    cookie_map["walmart.shippingPostalCode"] = postal
                ctx.add_cookies([
                    {"name": n, "value": v, "domain": ".walmart.ca", "path": "/"}
                    for n, v in cookie_map.items()
                ])
            page = ctx.new_page()
            polite = PoliteBrowser(page)
            try:
                for store in stores:
                    seen: set[str] = set()
                    store_rows = rows_by_store[store]
                    if store == "nofrills":
                        # Establish origin/session, then API calls in-page.
                        first_url = targets_by_store[store][0][1] if targets_by_store.get(store) else "https://www.nofrills.ca/"
                        polite.goto(search_url("nofrills", targets_by_store[store][0][0]) if targets_by_store.get(store) else first_url)
                    for label, listing_url in targets_by_store.get(store, []):
                        empty_streak = 0
                        for page_num in range(1, max_pages + 1):
                            if store == "nofrills":
                                offset = 1 + (page_num - 1) * 48
                                status, rows, total = fetch_nofrills_in_page(
                                    page, label, offset, nofrills_store_id, polite)
                                location = {}
                            else:
                                url = listing_url if page_num == 1 else with_page_param(listing_url, page_num)
                                status = polite.goto(url, WAIT_SELECTORS.get(store))
                                html = page.content()
                                if store == "walmart":
                                    location, rows = parse_walmart_page(html, url)
                                    actual = str(location.get("storeId") or location.get("pickupStore") or "?")
                                    print(f"  [{store}] {label!r} p{page_num}: HTTP {status}, "
                                          f"store {actual} ({location.get('city')}, {location.get('postalCode')})")
                                    if store_id and actual not in ("?", str(store_id)):
                                        print(f"  WARNING: expected store {store_id}, Walmart used {actual}")
                                else:
                                    from scrapy.http import HtmlResponse
                                    resp = HtmlResponse(url=page.url, body=html.encode(), encoding="utf-8")
                                    spider = DOM_SPIDERS[store]()
                                    rows = [dict(i) for i in spider.extract_items_from_response(resp, listing_url=listing_url)]
                                    location = {}
                                    print(f"  [{store}] {label!r} p{page_num}: HTTP {status}, {len(rows)} items")
                            new = 0
                            for row in rows:
                                if row.get("url") and row["url"] not in seen:
                                    seen.add(row["url"])
                                    store_rows.append(row)
                                    new += 1
                            print(f"  [{store}] {label!r} p{page_num}: {len(rows)} items ({new} new)")
                            empty_streak = empty_streak + 1 if new == 0 else 0
                            if empty_streak >= 2:
                                break
            finally:
                page.close()
    finally:
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except Exception:
                proc.kill()
            print("launched Chrome stopped (profile kept)")
    return rows_by_store


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--stores", default="all", help="all, walmart, nofrills, foodbasics, tnt (comma-separated)")
    parser.add_argument("--mode", default="discover")
    parser.add_argument("--shard", default="auto")
    parser.add_argument("--max-pages", type=int, default=5)
    parser.add_argument("--query", default=None, help="single search term instead of seeds")
    parser.add_argument("--store-id", default=None,
                        help="Walmart store id to pin (default: WALMART_STORE_ID env / ScrapyCrawlers/.env)")
    parser.add_argument("--postal-code", default=None, help="Default: WALMART_POSTAL_CODE env / .env")
    parser.add_argument("--nofrills-store-id", default=None, help="Default: NOFRILLS_STORE_ID env / .env")
    parser.add_argument("--port", type=int, default=9222)
    parser.add_argument("--chrome", default=None)
    parser.add_argument("--profile-dir", default=None)
    parser.add_argument("--attach-only", action="store_true")
    parser.add_argument("--out-dir", default=str(SCRAPY_ROOT / "out"))
    args = parser.parse_args()

    stores = STORES if args.stores == "all" else [s.strip() for s in args.stores.split(",") if s.strip()]
    shard = resolve_shard(args.shard)
    targets = {s: build_targets(s, args.query, args.mode, shard) for s in stores}
    rows_by_store = run_cdp_fetch(
        stores, targets, args.max_pages,
        store_id=args.store_id, postal_code=args.postal_code,
        nofrills_store_id=args.nofrills_store_id, port=args.port,
        chrome=args.chrome, profile_dir=args.profile_dir,
        attach_only=args.attach_only,
    )
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    failures = []
    for store, rows in rows_by_store.items():
        path = out_dir / f"{store}.jsonl"
        with path.open("w", encoding="utf-8") as fh:
            for row in rows:
                fh.write(json.dumps(row) + "\n")
        print(f"{store}: wrote {len(rows)} items to {path}")
        if not rows:
            failures.append(store)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
