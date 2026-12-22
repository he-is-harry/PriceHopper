"""Generate 7-day sharded discovery seed files for all four grocery stores."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List
from urllib.parse import urlencode

GROCERY_TERMS: List[str] = [
    "milk", "eggs", "bread", "butter", "cheese", "yogurt", "cream",
    "chicken", "beef", "pork", "salmon", "shrimp", "tofu", "bacon",
    "apples", "bananas", "oranges", "berries", "grapes", "avocado", "tomatoes",
    "potatoes", "onions", "carrots", "broccoli", "lettuce", "spinach", "mushrooms",
    "rice", "pasta", "flour", "sugar", "oatmeal", "cereal", "olive oil",
    "coca-cola", "pepsi", "orange juice", "apple juice", "coffee", "tea", "water",
    "chips", "crackers", "cookies", "chocolate", "ice cream", "peanut butter", "jam",
    "canned soup", "canned beans", "tomato sauce", "ketchup", "mayonnaise", "soy sauce",
    "toilet paper", "paper towel", "dish soap", "laundry detergent", "frozen pizza",
]

STORE_SEARCH_PATTERNS: Dict[str, str] = {
    "walmart": "https://www.walmart.ca/search?{query}",
    "nofrills": "https://www.nofrills.ca/search?{query}",
    "foodbasics": "https://www.foodbasics.ca/search?{query}",
    "tnt": "https://www.tntsupermarket.com/eng/search.html?{query}",
}

STORE_QUERY_PARAM: Dict[str, str] = {
    "walmart": "q",
    "nofrills": "search-bar",
    "foodbasics": "searchTerm",
    "tnt": "query",
}


def build_seeds(store: str) -> Dict[str, object]:
    param = STORE_QUERY_PARAM[store]
    template = STORE_SEARCH_PATTERNS[store]
    seeds = []
    for idx, term in enumerate(GROCERY_TERMS):
        query_str = urlencode({param: term})
        seeds.append(
            {
                "label": term,
                "url": template.format(query=query_str),
                "shard": idx % 7,
            }
        )
    return {"store": store, "total_seeds": len(seeds), "seeds": seeds}


def main() -> None:
    seeds_dir = Path(__file__).resolve().parents[1] / "seeds"
    seeds_dir.mkdir(parents=True, exist_ok=True)
    for store in STORE_SEARCH_PATTERNS:
        out_path = seeds_dir / f"{store}.json"
        out_path.write_text(json.dumps(build_seeds(store), indent=2) + "\n", encoding="utf-8")
        print(f"Wrote {out_path}")


if __name__ == "__main__":
    main()
