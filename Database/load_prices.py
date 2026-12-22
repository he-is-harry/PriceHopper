"""Idempotent JSONL-to-Postgres loader with validation, category mapping, and safety gate."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRAPY_ROOT = REPO_ROOT / "ScrapyCrawlers"
if str(SCRAPY_ROOT) not in sys.path:
    sys.path.insert(0, str(SCRAPY_ROOT))

from ScrapyCrawlers.parsing import canonicalize_company  # noqa: E402

DEFAULT_CATEGORIES_FILE = REPO_ROOT / "Database" / "Files" / "product_categories.txt"


def _normalize_category(name: str) -> str:
    return " ".join(w[0].upper() + w[1:] for w in name.split() if w)


def parse_category_rules(categories_file: Path = DEFAULT_CATEGORIES_FILE) -> List[Tuple[List[str], List[str]]]:
    """Parse product_categories.txt into (keywords, categories) rules."""
    if not categories_file.exists():
        return []
    rules: List[Tuple[List[str], List[str]]] = []
    for raw_line in categories_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or "->" not in line:
            continue
        left, right = line.split("->", 1)
        keywords = [kw.strip().lower() for kw in left.replace("|", " ").split() if kw.strip()]
        categories = [_normalize_category(cat.strip()) for cat in right.split(",") if cat.strip()]
        if keywords and categories:
            rules.append((keywords, categories))
    return rules


def match_categories(product_name: str, rules: List[Tuple[List[str], List[str]]]) -> List[str]:
    lowered = product_name.lower()
    matched: List[str] = []
    seen = set()
    for keywords, categories in rules:
        if any(kw in lowered for kw in keywords):
            for cat in categories:
                if cat not in seen:
                    seen.add(cat)
                    matched.append(cat)
    return matched


def load_and_validate_jsonl(
    jsonl_path: Path,
    default_company: Optional[str] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    """Read, validate, and deduplicate a spider JSONL output file by URL."""
    by_url: Dict[str, Dict[str, Any]] = {}
    raw_count = 0
    invalid_count = 0
    duplicate_count = 0

    if not jsonl_path.exists():
        return [], {"raw_count": 0, "invalid_count": 0, "duplicate_count": 0, "valid_count": 0}

    for line in jsonl_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        raw_count += 1
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            invalid_count += 1
            continue

        name = str(row.get("name") or row.get("product_name") or "").strip()[:512]
        url = str(row.get("url") or row.get("product_url") or "").strip()[:2048]
        raw_price = row.get("price") if row.get("price") is not None else row.get("unit_price")
        try:
            price = round(float(raw_price), 2)
        except (TypeError, ValueError):
            price = -1.0

        parsed_url = urlparse(url)
        if not name or parsed_url.scheme not in ("http", "https") or not parsed_url.netloc:
            invalid_count += 1
            continue
        if not (0 < price < 1000):
            invalid_count += 1
            continue

        company = canonicalize_company(str(row.get("company") or row.get("store_name") or default_company or url))
        if not company:
            invalid_count += 1
            continue

        normalized = {
            "name": name,
            "price": price,
            "scientific_price": row.get("scientific_price"),
            "sci_unit_amount": row.get("sci_unit_amount"),
            "sci_unit": (str(row["sci_unit"])[:16] if row.get("sci_unit") else None),
            "company": company[:64],
            "url": url,
            "image": (str(row.get("image") or row.get("image_url"))[:2048] if (row.get("image") or row.get("image_url")) else None),
            "source_listing_url": (str(row["source_listing_url"])[:2048] if row.get("source_listing_url") else None),
        }

        if url in by_url:
            duplicate_count += 1
        by_url[url] = normalized

    valid_rows = list(by_url.values())
    stats = {
        "raw_count": raw_count,
        "invalid_count": invalid_count,
        "duplicate_count": duplicate_count,
        "valid_count": len(valid_rows),
    }
    return valid_rows, stats


def check_safety_gate(new_count: int, previous_count: int, force: bool = False) -> Tuple[bool, str]:
    if new_count <= 0:
        return False, "Safety gate failed: 0 valid items in crawl output."
    if not force and previous_count > 0 and new_count < 0.5 * previous_count:
        return (
            False,
            f"Safety gate failed: new_count ({new_count}) is < 50% of previous_count ({previous_count}).",
        )
    return True, "ok"


def connect_db() -> Any:
    import psycopg2
    from psycopg2.extensions import parse_dsn

    dsn = os.environ.get("DATABASE_URL")
    if dsn:
        parsed = parse_dsn(dsn)
        host = parsed.get("host", "")
        if host not in ("localhost", "127.0.0.1", "") and "sslmode" not in parsed:
            return psycopg2.connect(dsn, sslmode="require")
        return psycopg2.connect(dsn)

    db_url = os.environ.get("PRICE_SCRAPING_DATABASE_URL")
    db_user = os.environ.get("PRICE_SCRAPING_DATABASE_USERNAME")
    db_pass = os.environ.get("PRICE_SCRAPING_DATABASE_PASSWORD")
    if not (db_url and db_user and db_pass):
        raise RuntimeError(
            "Missing database credentials: set DATABASE_URL or "
            "PRICE_SCRAPING_DATABASE_URL + PRICE_SCRAPING_DATABASE_USERNAME + PRICE_SCRAPING_DATABASE_PASSWORD."
        )
    parsed = parse_dsn(db_url)
    host = parsed.get("host", "")
    kwargs: Dict[str, Any] = {
        "database": parsed["dbname"],
        "user": db_user,
        "password": db_pass,
        "host": host,
        "port": parsed.get("port", 5432),
    }
    if host not in ("localhost", "127.0.0.1", "") and "sslmode" not in parsed:
        kwargs["sslmode"] = "require"
    return psycopg2.connect(**kwargs)


def _get_previous_count(cur: Any, company: str) -> int:
    cur.execute(
        "SELECT items_seen FROM scrape_runs WHERE store = %s AND status = 'success' "
        "ORDER BY started_at DESC LIMIT 1",
        (company,),
    )
    row = cur.fetchone()
    if row and row[0]:
        return int(row[0])
    cur.execute("SELECT COUNT(*) FROM products WHERE company = %s AND is_stale = FALSE", (company,))
    return int(cur.fetchone()[0])


def load_to_postgres(
    rows: List[Dict[str, Any]],
    store_company: str,
    mode: str = "discover",
    shard: Optional[str] = None,
    force: bool = False,
) -> int:
    rules = parse_category_rules()
    conn = connect_db()
    loaded = 0
    try:
        with conn:
            with conn.cursor() as cur:
                prev_count = _get_previous_count(cur, store_company)
                ok, reason = check_safety_gate(len(rows), prev_count, force=force)
                if not ok:
                    cur.execute(
                        "INSERT INTO scrape_runs (store, finished_at, mode, shard, items_seen, items_loaded, status, notes) "
                        "VALUES (%s, now(), %s, %s, %s, 0, 'rejected', %s)",
                        (store_company, mode, shard, len(rows), reason),
                    )
                    conn.commit()
                    raise RuntimeError(reason)

                cat_cache: Dict[str, int] = {}
                for row in rows:
                    cur.execute(
                        """
                        INSERT INTO products (
                            name, price, scientific_price, sci_unit_amount, sci_unit,
                            company, url, image, source_listing_url, first_seen_at, last_seen_at, is_stale
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, now(), now(), FALSE)
                        ON CONFLICT (url) DO UPDATE SET
                            name = EXCLUDED.name,
                            price = EXCLUDED.price,
                            scientific_price = EXCLUDED.scientific_price,
                            sci_unit_amount = EXCLUDED.sci_unit_amount,
                            sci_unit = EXCLUDED.sci_unit,
                            image = COALESCE(EXCLUDED.image, products.image),
                            source_listing_url = COALESCE(EXCLUDED.source_listing_url, products.source_listing_url),
                            last_seen_at = now(),
                            is_stale = FALSE
                        RETURNING product_id
                        """,
                        (
                            row["name"],
                            row["price"],
                            row["scientific_price"],
                            row["sci_unit_amount"],
                            row["sci_unit"],
                            row["company"],
                            row["url"],
                            row["image"],
                            row["source_listing_url"],
                        ),
                    )
                    product_id = cur.fetchone()[0]
                    loaded += 1

                    for cat_name in match_categories(row["name"], rules):
                        if cat_name not in cat_cache:
                            cur.execute(
                                "INSERT INTO categories (category_name) VALUES (%s) "
                                "ON CONFLICT (category_name) DO NOTHING",
                                (cat_name,),
                            )
                            cur.execute(
                                "SELECT category_id FROM categories WHERE category_name = %s",
                                (cat_name,),
                            )
                            cat_cache[cat_name] = cur.fetchone()[0]
                        cur.execute(
                            "INSERT INTO product_categories (category_id, product_id) VALUES (%s, %s) "
                            "ON CONFLICT DO NOTHING",
                            (cat_cache[cat_name], product_id),
                        )

                cur.execute(
                    "UPDATE products SET is_stale = TRUE "
                    "WHERE company = %s AND last_seen_at < now() - interval '7 days'",
                    (store_company,),
                )
                cur.execute(
                    "INSERT INTO scrape_runs (store, finished_at, mode, shard, items_seen, items_loaded, status, notes) "
                    "VALUES (%s, now(), %s, %s, %s, %s, 'success', 'Loaded cleanly')",
                    (store_company, mode, shard, len(rows), loaded),
                )
    finally:
        conn.close()
    return loaded


def main() -> int:
    parser = argparse.ArgumentParser(description="Load validated spider JSONL output into Postgres.")
    parser.add_argument("--input", required=True, help="Path to JSONL file.")
    parser.add_argument("--store", required=True, help="Store key or canonical company name.")
    parser.add_argument("--mode", default="discover", help="Run mode (discover/refresh).")
    parser.add_argument("--shard", default=None, help="Shard identifier.")
    parser.add_argument("--force", action="store_true", help="Bypass <50% safety gate.")
    parser.add_argument("--dry-run", action="store_true", help="Validate JSONL only; skip DB writes.")
    args = parser.parse_args()

    store_company = canonicalize_company(args.store)
    rows, stats = load_and_validate_jsonl(Path(args.input), default_company=store_company)
    print(f"Validation summary for {store_company}: {stats}")

    if args.dry_run:
        return 0

    try:
        loaded = load_to_postgres(
            rows,
            store_company=store_company,
            mode=args.mode,
            shard=args.shard,
            force=args.force,
        )
        print(f"Successfully upserted {loaded} products for {store_company}.")
        return 0
    except Exception as exc:
        print(f"Loader failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
