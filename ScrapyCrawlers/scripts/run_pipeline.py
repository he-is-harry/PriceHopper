"""Full daily pipeline: fetch each store slowly, then load prices.

Default fetch engine is CDP (--engine cdp): a real, headed Chrome
attached over the Chrome DevTools Protocol via scripts/cdp_fetch.py.
That is the standard path because real-browser sessions survive the
stores' bot checks far better than headless/plain requests, and the
Walmart session can be pinned to one store (WALMART_STORE_ID / WALMART_POSTAL_CODE from
the environment or ScrapyCrawlers/.env - see .env.example). Stores
are fetched one at a time, with a random 3-10s
sleep between requests.

--engine scrapy falls back to the Scrapy spiders (plain HTTP for
Walmart/No Frills, headless Playwright for Food Basics/T&T), which
is what CI uses since runners have no persistent Chrome profile.

After fetching, each store's JSONL goes to Database/load_prices.py.
By default the loader is --dry-run (validate only); pass --load to
write to Postgres (needs DATABASE_URL or PRICE_SCRAPING_DATABASE_*).

Examples:
    # Standard daily run (CDP, today's shard, validate only):
    python scripts/run_pipeline.py

    # One store by CDP, actually loading into the database:
    python scripts/run_pipeline.py --stores walmart --load

    # Quick smoke test - one search term, one page:
    python scripts/run_pipeline.py --stores walmart --query milk --max-pages 1

    # Old spider-based fetching:
    python scripts/run_pipeline.py --engine scrapy --stores walmart

Pace maths: 60 seed searches per store in 7 shards, so a daily run
is ~9 searches per store. At up to --max-pages pages each with
3-10s sleeps plus page load time, budget roughly 10 min per store
per day (more for browser-heavy stores, or --shard all).
"""

from __future__ import annotations

import argparse
import datetime
import json
import subprocess
import sys
import time
from pathlib import Path

SCRAPY_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SCRAPY_ROOT.parent
OUT_DIR = SCRAPY_ROOT / "out"
STORES = ["walmart", "nofrills", "foodbasics", "tnt"]


def resolve_shard(shard: str) -> str:
    if shard != "auto":
        return shard
    # Sunday=0 .. Saturday=6, matching seeds/*.json and the CI workflow.
    return str((datetime.date.today().weekday() + 1) % 7)


def count_seeds(store: str, shard: str) -> int:
    path = SCRAPY_ROOT / "seeds" / f"{store}.json"
    if not path.exists():
        return 0
    seeds = json.loads(path.read_text(encoding="utf-8")).get("seeds", [])
    if shard == "all":
        return len(seeds)
    return sum(1 for s in seeds if str(s.get("shard")) == shard)


def count_lines(path: Path) -> int:
    return len(path.read_text(encoding="utf-8").splitlines()) if path.exists() else 0


def run(cmd, cwd) -> int:
    print("\n$ " + " ".join(str(c) for c in cmd), flush=True)
    started = time.time()
    result = subprocess.run(cmd, cwd=cwd)
    print(f"  (exit {result.returncode} after {time.time() - started:.0f}s)", flush=True)
    return result.returncode


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--engine",
        choices=["cdp", "scrapy"],
        default="cdp",
        help="Fetch engine: cdp = real Chrome over CDP (default, local), "
             "scrapy = Scrapy spiders (used by CI).",
    )
    parser.add_argument(
        "--stores",
        default="all",
        help="Comma-separated stores (all, walmart, nofrills, foodbasics, tnt). Default: all.",
    )
    parser.add_argument("--mode", default="discover", help="Crawl mode: discover or refresh.")
    parser.add_argument(
        "--shard",
        default="auto",
        help="Seed shard: 0-6, all, or auto (today's weekday). Default: auto.",
    )
    parser.add_argument("--max-pages", type=int, default=5, help="Max listing pages per search.")
    parser.add_argument("--query", default=None, help="Single search term instead of seeds.")
    parser.add_argument("--load", action="store_true", help="Write to Postgres (default: dry-run).")
    parser.add_argument("--force", action="store_true", help="Bypass loader <50% safety gate.")
    # CDP engine options
    parser.add_argument("--cdp-port", type=int, default=9222, help="Chrome remote-debugging port.")
    parser.add_argument("--cdp-profile-dir", default=None, help="Chrome profile dir (default: out/chrome-profile).")
    parser.add_argument("--cdp-attach-only", action="store_true",
                        help="Attach to a Chrome you launched yourself instead of launching one.")
    parser.add_argument("--walmart-store-id", default=None,
                        help="Walmart store to pin (default: WALMART_STORE_ID env / ScrapyCrawlers/.env).")
    parser.add_argument("--walmart-postal-code", default=None, help="Default: WALMART_POSTAL_CODE env / .env")
    parser.add_argument("--nofrills-store-id", default=None,
                        help="No Frills store id (default: NOFRILLS_STORE_ID env / .env).")
    args = parser.parse_args()

    stores = STORES if args.stores == "all" else [s.strip() for s in args.stores.split(",") if s.strip()]
    unknown = [s for s in stores if s not in STORES]
    if unknown:
        print(f"Unknown stores: {unknown} (choose from {STORES})", file=sys.stderr)
        return 2

    shard = resolve_shard(args.shard)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    seconds_per_page = 20 if args.engine == "cdp" else 13
    print(f"Pipeline: engine={args.engine} stores={stores} mode={args.mode} shard={shard} "
          f"max_pages={args.max_pages} load={args.load}")
    print("Pace: 1 request at a time, random ~3-10s between requests.")
    if not args.query:
        for store in stores:
            n = count_seeds(store, shard)
            print(f"  {store}: {n} searches x up to {args.max_pages} pages "
                  f"(~{n * args.max_pages * seconds_per_page / 60:.0f} min fetching at most)")

    failures: list[str] = []
    outputs: dict[str, Path] = {}

    if args.engine == "cdp":
        cmd = [
            sys.executable, str(SCRAPY_ROOT / "scripts" / "cdp_fetch.py"),
            "--stores", ",".join(stores),
            "--mode", args.mode,
            "--shard", shard,
            "--max-pages", str(args.max_pages),
            "--port", str(args.cdp_port),
            "--out-dir", str(OUT_DIR),
        ]
        # Only pass store settings explicitly when given; otherwise
        # cdp_fetch.py resolves them from env / ScrapyCrawlers/.env.
        if args.walmart_store_id:
            cmd += ["--store-id", args.walmart_store_id]
        if args.walmart_postal_code:
            cmd += ["--postal-code", args.walmart_postal_code]
        if args.nofrills_store_id:
            cmd += ["--nofrills-store-id", args.nofrills_store_id]
        if args.query:
            cmd += ["--query", args.query]
        if args.cdp_profile_dir:
            cmd += ["--profile-dir", args.cdp_profile_dir]
        if args.cdp_attach_only:
            cmd.append("--attach-only")
        fetch_rc = run(cmd, cwd=SCRAPY_ROOT)
        for store in stores:
            output = OUT_DIR / f"{store}.jsonl"
            items = count_lines(output)
            print(f"  {store}: fetch exit={fetch_rc}, {items} items in {output}")
            if items:
                outputs[store] = output
            else:
                failures.append(f"{store}: CDP fetch produced 0 items")
    else:
        for store in stores:
            output = OUT_DIR / f"{store}.jsonl"
            cmd = [
                sys.executable, "-m", "scrapy", "crawl", store,
                "-a", f"mode={args.mode}",
                "-a", f"shard={shard}",
                "-a", f"max_pages={args.max_pages}",
            ]
            if args.query:
                cmd += ["-a", f"query={args.query}"]
            # Explicit store args only; spiders otherwise read env/.env.
            if store == "walmart":
                if args.walmart_store_id:
                    cmd += ["-a", f"store_id={args.walmart_store_id}"]
                if args.walmart_postal_code:
                    cmd += ["-a", f"postal_code={args.walmart_postal_code}"]
            elif store == "nofrills" and args.nofrills_store_id:
                cmd += ["-a", f"store_id={args.nofrills_store_id}"]
            cmd += ["-O", str(output), "-L", "INFO"]
            crawl_rc = run(cmd, cwd=SCRAPY_ROOT)
            items = count_lines(output)
            print(f"  {store}: crawl exit={crawl_rc}, {items} items in {output}")
            if crawl_rc != 0 or items == 0:
                failures.append(f"{store}: crawl failed or produced 0 items")
            else:
                outputs[store] = output

    for store in stores:
        if store not in outputs:
            continue
        output = outputs[store]
        load_cmd = [
            sys.executable, str(REPO_ROOT / "Database" / "load_prices.py"),
            "--input", str(output),
            "--store", store,
            "--mode", args.mode,
            "--shard", shard,
        ]
        if not args.load:
            load_cmd.append("--dry-run")
        if args.force:
            load_cmd.append("--force")
        load_rc = run(load_cmd, cwd=REPO_ROOT)
        if load_rc != 0:
            failures.append(f"{store}: loader exit={load_rc}")

    print("\n=== Pipeline summary ===")
    if failures:
        for failure in failures:
            print(f"  FAILED: {failure}")
        return 1
    print("  all stores OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
