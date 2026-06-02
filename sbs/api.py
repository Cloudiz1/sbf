import os
import json
import time
import requests
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field


BAZAAR_CACHE_FILE = "bazaar_cache.json"
REBOUND_CACHE_FILE = "rebound_cache.json"


@dataclass
class Config:
    min_price: int = 10000
    min_vol: int = 1000
    min_margin: float = 0.25
    min_rebound: float = 0.15
    cache_duration: int = 300
    rebound_cache_duration: int = 86400
    request_delay: float = 0.2
    max_retries: int = 3
    workers: int = 5


def load_bazaar_products(config: Config) -> dict | None:
    if os.path.exists(BAZAAR_CACHE_FILE):
        with open(BAZAAR_CACHE_FILE) as f:
            data = json.load(f)
            if time.time() - data["timestamp"] < config.cache_duration:
                return data["products"]
    return None


def save_bazaar_products(products: dict) -> None:
    with open(BAZAAR_CACHE_FILE, "w") as f:
        json.dump({"timestamp": time.time(), "products": products}, f)


def load_rebound_cache(config: Config) -> dict | None:
    if os.path.exists(REBOUND_CACHE_FILE):
        with open(REBOUND_CACHE_FILE) as f:
            data = json.load(f)
            if time.time() - data["timestamp"] < config.rebound_cache_duration:
                return data["averages"]
    return None


def save_rebound_cache(averages: dict) -> None:
    with open(REBOUND_CACHE_FILE, "w") as f:
        json.dump({"timestamp": time.time(), "averages": averages}, f)


def fetch_bazaar(config: Config) -> dict:
    products = load_bazaar_products(config)
    if not products:
        resp = requests.get(
            "https://api.hypixel.net/v2/skyblock/bazaar", timeout=15
        )
        resp.raise_for_status()
        products = resp.json()["products"]
        save_bazaar_products(products)
    return products


def filter_items(
    products: dict, filter_mode: str, config: Config
) -> dict:
    if filter_mode == "enchantments":
        items = {k: v for k, v in products.items() if "ENCHANTMENT" in k}
    elif filter_mode == "shards":
        items = {k: v for k, v in products.items() if "SHARD" in k}
    else:
        items = {k: v for k, v in products.items() if "ENCHANTMENT" not in k}
        items = {k: v for k, v in items.items() if "SHARD" not in k}

    items = {
        k: v for k, v in items.items()
        if v["quick_status"]["buyPrice"] > config.min_price
    }
    items = {
        k: v for k, v in items.items()
        if (
            v["quick_status"]["buyMovingWeek"] > config.min_vol
            and v["quick_status"]["sellMovingWeek"] > config.min_vol
        )
    }
    return items


def compute_margin_flips(
    items: dict, config: Config
) -> list[dict]:
    flips = []
    for data in items.values():
        name = data.get("product_id", "Unknown")
        sell_summary = data.get("sell_summary", [])
        buy_summary = data.get("buy_summary", [])
        quick_status = data.get("quick_status", {})

        lowest_sell_offer = (
            buy_summary[0]["pricePerUnit"] if buy_summary else 0
        )
        highest_buy_order = (
            sell_summary[0]["pricePerUnit"] if sell_summary else 0
        )
        buy_vol = quick_status.get("buyMovingWeek", 0)
        sell_vol = quick_status.get("sellMovingWeek", 0)

        if lowest_sell_offer > 0 and highest_buy_order > 0:
            margin = (
                lowest_sell_offer - highest_buy_order
            ) / highest_buy_order
            if margin > config.min_margin:
                flips.append({
                    "type": "Margin",
                    "name": name,
                    "pct": margin * 100,
                    "buy_price": highest_buy_order,
                    "sell_price": lowest_sell_offer,
                    "buy_vol": buy_vol,
                    "sell_vol": sell_vol,
                    "week_avg": None,
                    "link": f"https://skyblock.finance/items/{name}",
                })
    flips.sort(key=lambda f: f["pct"], reverse=True)
    return flips


def compute_rebound_flips(
    items: dict, weekly_avgs: dict, config: Config
) -> list[dict]:
    flips = []
    for data in items.values():
        name = data.get("product_id", "Unknown")
        sell_summary = data.get("sell_summary", [])
        quick_status = data.get("quick_status", {})

        highest_buy_order = (
            sell_summary[0]["pricePerUnit"] if sell_summary else 0
        )
        vol = quick_status.get("buyMovingWeek", 0)
        week_avg = weekly_avgs.get(name)

        if week_avg and highest_buy_order > 0:
            rebound = (week_avg - highest_buy_order) / highest_buy_order
            if rebound > config.min_rebound:
                flips.append({
                    "type": "Rebound",
                    "name": name,
                    "pct": rebound * 100,
                    "buy_price": highest_buy_order,
                    "sell_price": None,
                    "buy_vol": vol,
                    "sell_vol": None,
                    "week_avg": week_avg,
                    "link": f"https://skyblock.finance/items/{name}",
                })
    flips.sort(key=lambda f: f["pct"], reverse=True)
    return flips


def build_placeholder_rows(items: dict) -> list[dict]:
    rows = []
    for data in items.values():
        name = data.get("product_id", "Unknown")
        quick_status = data.get("quick_status", {})
        rows.append({
            "type": "Rebound",
            "name": name,
            "pct": None,
            "buy_price": None,
            "sell_price": None,
            "buy_vol": quick_status.get("buyMovingWeek", 0),
            "sell_vol": None,
            "week_avg": None,
            "link": None,
        })
    return rows


def fetch_weekly_avg(product_id: str, config: Config) -> float | None:
    for attempt in range(config.max_retries):
        try:
            time.sleep(config.request_delay)
            response = requests.get(
                f"https://sky.coflnet.com/api/bazaar/{product_id}/history/week",
                timeout=10,
            )
            if response.status_code == 429:
                time.sleep((attempt + 1) * 10)
                continue
            if response.status_code != 200:
                return None
            history = response.json()
            if not history:
                return None
            total = 0
            count = 0
            for order in history:
                buy_price = order.get("buy", 0)
                if buy_price > 0:
                    total += buy_price
                    count += 1
            if count == 0:
                return None
            return total / count
        except requests.RequestException:
            if attempt < config.max_retries - 1:
                time.sleep(2**attempt)
            else:
                return None
    return None


def fetch_all_weekly_avgs(
    product_ids: list[str], config: Config,
    progress_callback=None
) -> dict:
    total = len(product_ids)
    completed = 0
    results = {}
    with ThreadPoolExecutor(max_workers=config.workers) as executor:
        future_to_id = {
            executor.submit(fetch_weekly_avg, pid, config): pid
            for pid in product_ids
        }
        for future in as_completed(future_to_id):
            pid = future_to_id[future]
            completed += 1
            if progress_callback:
                progress_callback(completed, total)
            try:
                result = future.result()
                if result is not None:
                    results[pid] = result
            except Exception:
                pass
    return results
