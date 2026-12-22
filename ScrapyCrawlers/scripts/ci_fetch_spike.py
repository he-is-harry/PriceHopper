"""Phase 0 CI Fetch & robots.txt Spike.

Tests plain HTTP GET, Playwright headless Chromium, and robots.txt rules
for each configured grocery store from the current runner environment.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from dataclasses import dataclass
from typing import Dict, List, Optional
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import requests

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/148.0.0.0 Safari/537.36"
)

DEFAULT_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-CA,en;q=0.9",
}

BLOCK_PATTERNS = [
    re.compile(r"px-captcha", re.I),
    re.compile(r"cf-browser-verification|just a moment|cloudflare", re.I),
    re.compile(r"access denied", re.I),
    re.compile(r"verify you are human|are you a robot|captcha", re.I),
    re.compile(r"incapsula|imperva", re.I),
]


@dataclass(frozen=True)
class StoreProbe:
    key: str
    name: str
    test_url: str
    product_markers: List[str]
    wait_selector: str


STORE_PROBES: Dict[str, StoreProbe] = {
    "walmart": StoreProbe(
        key="walmart",
        name="Walmart",
        test_url="https://www.walmart.ca/search?q=milk",
        product_markers=['"__NEXT_DATA__"', 'data-testid="item-stack"', 'data-testid="productTileImage"'],
        wait_selector='div[data-testid="item-stack"]',
    ),
    "nofrills": StoreProbe(
        key="nofrills",
        name="No Frills",
        test_url="https://www.nofrills.ca/search?search-bar=milk",
        product_markers=['"__NEXT_DATA__"', 'data-testid="product-grid-item"', "product-tile"],
        wait_selector='div[data-testid="product-grid-item"], div.product-tile',
    ),
    "foodbasics": StoreProbe(
        key="foodbasics",
        name="Food Basics",
        test_url="https://www.foodbasics.ca/search?searchTerm=milk",
        product_markers=["product-tile", "tile-product", "data-product-code"],
        wait_selector="div.product-tile, div.tile-product",
    ),
    "tnt": StoreProbe(
        key="tnt",
        name="T&T Supermarket",
        test_url="https://www.tntsupermarket.com/eng/search.html?query=milk",
        product_markers=["product-item", "__NEXT_DATA__", "product-card", "price"],
        wait_selector="li.product-item, div.product-card, main",
    ),
}


def check_robots(url: str) -> str:
    parsed = urlparse(url)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    rp = RobotFileParser()
    try:
        resp = requests.get(robots_url, headers={"User-Agent": USER_AGENT}, timeout=15)
        if resp.status_code >= 400:
            return f"HTTP {resp.status_code} (no robots.txt)"
        rp.parse(resp.text.splitlines())
        allowed_ua = rp.can_fetch(USER_AGENT, url)
        allowed_star = rp.can_fetch("*", url)
        return f"allowed(UA={allowed_ua}, *={allowed_star})"
    except Exception as exc:
        return f"error: {type(exc).__name__}"


def classify_body(body: str, markers: List[str]) -> str:
    if not body:
        return "empty"
    matched = [m for m in markers if m in body]
    if matched:
        return f"ok ({', '.join(matched[:2])})"
    for pat in BLOCK_PATTERNS:
        if pat.search(body):
            return f"blocked ({pat.pattern})"
    return f"no-markers (len={len(body)})"


def probe_http(probe: StoreProbe, output_dir: Optional[str]) -> str:
    try:
        resp = requests.get(probe.test_url, headers=DEFAULT_HEADERS, timeout=20)
        verdict = classify_body(resp.text, probe.product_markers)
        if output_dir:
            path = os.path.join(output_dir, f"{probe.key}_http.html")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(resp.text[:250_000])
        return f"HTTP {resp.status_code}: {verdict}"
    except Exception as exc:
        return f"error: {type(exc).__name__}: {exc}"


def probe_playwright(probe: StoreProbe, output_dir: Optional[str]) -> str:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return "skipped (playwright not installed)"

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(
                headless=True,
                args=["--disable-gpu", "--disable-dev-shm-usage", "--no-sandbox"],
            )
            context = browser.new_context(user_agent=USER_AGENT, locale="en-CA")
            page = context.new_page()
            resp = page.goto(probe.test_url, wait_until="domcontentloaded", timeout=45_000)
            status = resp.status if resp else "none"
            try:
                page.wait_for_selector(probe.wait_selector, timeout=10_000)
            except Exception:
                pass
            html = page.content()
            browser.close()

        verdict = classify_body(html, probe.product_markers)
        if output_dir:
            path = os.path.join(output_dir, f"{probe.key}_playwright.html")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(html[:250_000])
        return f"HTTP {status}: {verdict}"
    except Exception as exc:
        return f"error: {type(exc).__name__}: {exc}"


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Phase 0 CI fetch & robots.txt spike.")
    parser.add_argument(
        "--stores",
        default="all",
        help="Comma-separated store keys (walmart,nofrills,foodbasics,tnt) or 'all'.",
    )
    parser.add_argument("--no-playwright", action="store_true", help="Skip Playwright check.")
    parser.add_argument("--output-dir", default="", help="Optional directory to save HTML snapshots.")
    parser.add_argument("--markdown-summary", default="", help="Optional path to append Markdown table.")
    args = parser.parse_args()

    selected = list(STORE_PROBES.keys()) if args.stores == "all" else [
        s.strip().lower() for s in args.stores.split(",") if s.strip()
    ]
    unknown = [s for s in selected if s not in STORE_PROBES]
    if unknown:
        print(f"Unknown stores: {unknown}", file=sys.stderr)
        return 2

    if args.output_dir:
        os.makedirs(args.output_dir, exist_ok=True)

    rows = [
        "| Store | `robots.txt` | Plain HTTP | Playwright |",
        "|---|---|---|---|",
    ]
    for key in selected:
        probe = STORE_PROBES[key]
        robots_res = check_robots(probe.test_url)
        http_res = probe_http(probe, args.output_dir or None)
        pw_res = "skipped" if args.no_playwright else probe_playwright(probe, args.output_dir or None)
        rows.append(f"| {probe.name} | {robots_res} | {http_res} | {pw_res} |")

    table = "\n".join(rows)
    print(table)
    if args.markdown_summary:
        with open(args.markdown_summary, "a", encoding="utf-8") as fh:
            fh.write("## Phase 0 CI Fetch & Robots Spike\n\n")
            fh.write(table + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
