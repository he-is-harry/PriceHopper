"""Shared parsing, URL normalization, and store canonicalization helpers."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, Optional, Tuple
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

TRACKING_QUERY_PARAMS = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "fbclid",
    "gclid",
    "clickid",
    "athbdg",
    "athcpid",
    "athpgid",
    "athznid",
    "athcgid",
    "athmtid",
    "athieid",
    "athtvid",
    "athstid",
    "athguid",
    "athwpid",
    "sourceid",
    "adid",
    "wl0",
    "wl1",
    "wl2",
    "wl3",
    "wl4",
    "wl5",
    "wl6",
    "wl7",
    "wl8",
    "wl9",
    "wl10",
    "wl11",
    "wl12",
    "wl13",
}

IMAGE_SIZE_QUERY_PARAMS = {"odnheight", "odnwidth", "odnbg"}

DEFAULT_COMPANIES: Dict[str, str] = {
    "walmart": "Walmart",
    "tntsupermarket": "T&T Supermarket",
    "nofrills": "No Frills",
    "loblaws": "Loblaws",
    "foodbasics": "Food Basics",
}

_DOLLAR_RE = re.compile(r"\$\s*(\d+(?:,\d{3})*(?:\.\d{1,2})?)")
_CENTS_UNIT_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(?:¢|cents?)\s*(?:/|per)\s*(\d+(?:\.\d+)?)?\s*(g|kg|ml|l|lb|lbs|oz|ea|unit)\b",
    re.IGNORECASE,
)
_DOLLAR_UNIT_RE = re.compile(
    r"\$\s*(\d+(?:\.\d+)?)\s*(?:/|per)\s*(\d+(?:\.\d+)?)?\s*(g|kg|ml|l|lb|lbs|oz|ea|unit)\b",
    re.IGNORECASE,
)
_UNIT_ALIASES = {
    "lbs": "lb",
    "unit": "ea",
}


def load_company_map(companies_path: Optional[Path] = None) -> Dict[str, str]:
    mapping = dict(DEFAULT_COMPANIES)
    if companies_path is None:
        repo_root = Path(__file__).resolve().parents[2]
        companies_path = repo_root / "Database" / "Files" / "companies.txt"
    if companies_path.exists():
        for line in companies_path.read_text(encoding="utf-8").splitlines():
            if "|" not in line:
                continue
            name, domain = line.split("|", 1)
            name = name.strip()
            domain = domain.strip().lower()
            if name and domain:
                mapping[domain] = name
    return mapping


def canonicalize_company(value: str, company_map: Optional[Dict[str, str]] = None) -> str:
    if not value:
        return ""
    mapping = company_map or load_company_map()
    lowered = value.strip().lower()
    for domain_key, canonical in mapping.items():
        if domain_key in lowered or canonical.lower() == lowered:
            return canonical
    return value.strip()


def clean_url(url: Optional[str]) -> Optional[str]:
    if not url:
        return None
    url = url.strip()
    if not url:
        return None
    parsed = urlparse(url)
    if not parsed.scheme or not parsed.netloc:
        return url
    filtered_query = [
        (k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=False)
        if k.lower() not in TRACKING_QUERY_PARAMS
    ]
    return urlunparse((
        parsed.scheme.lower(),
        parsed.netloc.lower(),
        parsed.path,
        "",
        urlencode(filtered_query),
        "",
    ))


def clean_image_url(url: Optional[str]) -> Optional[str]:
    if not url:
        return None
    url = url.strip()
    if not url:
        return None
    parsed = urlparse(url)
    if not parsed.scheme or not parsed.netloc:
        return url
    filtered_query = [
        (k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=False)
        if k.lower() not in IMAGE_SIZE_QUERY_PARAMS
    ]
    return urlunparse((
        parsed.scheme.lower(),
        parsed.netloc.lower(),
        parsed.path,
        "",
        urlencode(filtered_query),
        "",
    ))


def _normalize_unit(unit: str) -> str:
    u = unit.strip().lower()
    if u == "l":
        return "L"
    return _UNIT_ALIASES.get(u, u)


def parse_price_info(
    price_text: Optional[str],
    unit_price_text: Optional[str] = None,
) -> Tuple[Optional[float], Optional[float], Optional[float], Optional[str]]:
    """Parse main price and optional scientific unit price.

    Returns (price, scientific_price, sci_unit_amount, sci_unit).
    """
    combined = " ".join(
        part.strip() for part in (price_text or "", unit_price_text or "") if part and part.strip()
    ).replace("\xa0", " ")
    if not combined:
        return None, None, None, None

    main_price: Optional[float] = None
    dollar_matches = _DOLLAR_RE.findall(combined)
    if dollar_matches:
        try:
            main_price = round(float(dollar_matches[0].replace(",", "")), 2)
        except ValueError:
            main_price = None

    sci_price: Optional[float] = None
    sci_amount: Optional[float] = None
    sci_unit: Optional[str] = None

    target_for_unit = (unit_price_text or combined).replace("\xa0", " ")
    cents_match = _CENTS_UNIT_RE.search(target_for_unit)
    if cents_match:
        sci_price = round(float(cents_match.group(1)) / 100.0, 4)
        sci_amount = float(cents_match.group(2) or 1.0)
        sci_unit = _normalize_unit(cents_match.group(3))
    else:
        dollar_unit_match = _DOLLAR_UNIT_RE.search(target_for_unit)
        if dollar_unit_match:
            sci_price = round(float(dollar_unit_match.group(1)), 4)
            sci_amount = float(dollar_unit_match.group(2) or 1.0)
            sci_unit = _normalize_unit(dollar_unit_match.group(3))

    return main_price, sci_price, sci_amount, sci_unit
