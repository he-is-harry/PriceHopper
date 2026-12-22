"""Walmart-only CDP probe (kept for quick one-store tests).

The general engine is scripts/cdp_fetch.py, and the standard daily
entry point is scripts/run_pipeline.py --engine cdp (the default).
This wrapper just fetches one Walmart search term through real
Chrome over CDP and writes out/walmart_cdp.jsonl:

    python scripts/cdp_walmart_probe.py --query milk --pages 2
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SCRAPY_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRAPY_ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from cdp_fetch import parse_walmart_page, run_cdp_fetch, search_url  # noqa: E402

# Backwards-compatible alias (earlier name in this script).
parse_page = parse_walmart_page


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--query", default="milk")
    parser.add_argument("--pages", type=int, default=1)
    parser.add_argument("--store-id", default=None,
                        help="Default: WALMART_STORE_ID env / ScrapyCrawlers/.env")
    parser.add_argument("--postal-code", default=None, help="Default: WALMART_POSTAL_CODE env / .env")
    parser.add_argument("--port", type=int, default=9222)
    parser.add_argument("--chrome", default=None)
    parser.add_argument("--profile-dir", default=None)
    parser.add_argument("--attach-only", action="store_true")
    parser.add_argument("--out", default=str(SCRAPY_ROOT / "out" / "walmart_cdp.jsonl"))
    args = parser.parse_args()

    result = run_cdp_fetch(
        ["walmart"],
        {"walmart": [(args.query, search_url("walmart", args.query))]},
        args.pages,
        store_id=args.store_id,
        postal_code=args.postal_code,
        port=args.port,
        chrome=args.chrome,
        profile_dir=args.profile_dir,
        attach_only=args.attach_only,
    )
    rows = result["walmart"]
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row) + "\n")
    print(f"wrote {len(rows)} items to {out_path}")
    return 0 if rows else 1


if __name__ == "__main__":
    raise SystemExit(main())
