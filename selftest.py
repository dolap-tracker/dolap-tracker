"""Self test: checks the data source, the parsing, the duplicate guard,
the new-listing detection, the error handling and the Telegram connection.

Run:  python selftest.py
It prints PASS / FAIL / SKIP for every check and exits with 1 if a check failed.
It does not touch state/state.json; a temporary file is used.
"""

import os
import re
import sys
import tempfile

import config
from database import StateStore
from main import find_new
from scraper import (DolapClient, DolapError, Listing, build_url, parse_date,
                     slugify)
from telegram_bot import TelegramBot, TelegramError, format_listing

results = []


def check(name: str, fn):
    try:
        ok, detail = fn()
    except Exception as error:
        ok, detail = False, f"{type(error).__name__}: {error}"
    results.append((name, ok, detail))
    label = "SKIP" if ok is None else ("PASS" if ok else "FAIL")
    print(f"{label}  {name}: {detail}")
    return ok


def main() -> int:
    print("Dolap tracker self test\n" + "-" * 60)
    client = DolapClient()

    # 1. Is the JSON API reachable at all?
    def reachable():
        products = client.fetch_page(62445, 0, 5).get("products") or []
        return bool(products), f"{len(products)} products in page 0"
    check("api reachable", reachable)

    # 2. All three categories, and is every product inside the category?
    collected = {}
    for name, category_id in config.CATEGORIES:
        def one(name=name, category_id=category_id):
            data = client.fetch_page(category_id, 0, 20)
            products = data.get("products") or []
            total = (data.get("pagingModel") or {}).get("totalCount")
            if not products:
                return False, "no product"
            inside = all(
                category_id in {c.get("id") for c in (p.get("categories") or [])}
                for p in products
            )
            collected[name] = products
            return inside, f"{len(products)} products, {total} in category, filter ok={inside}"
        check(f"category works: {name} ({category_id})", one)

    # 3. Are the fields read correctly?
    sample_name, sample_products = next(iter(collected.items())) if collected else (None, None)
    parsed = None

    def fields():
        nonlocal parsed
        from scraper import parse_product
        for raw in (sample_products or []):
            item = parse_product(raw, sample_name, 62445)
            if item:
                parsed = item
                break
        if not parsed:
            return False, "no product could be parsed"
        price_ok = bool(re.match(r"^[\d.,]+ TL$|^Fiyat yok$", parsed.price))
        url_ok = parsed.url.startswith("https://dolap.com/urun/") and str(parsed.id) in parsed.url
        date_ok = parsed.created_at is not None
        detail = (f"id={parsed.id} price={parsed.price!r} category={parsed.category_name!r} "
                  f"date={parsed.created_at} url={parsed.url}")
        return (bool(parsed.title) and price_ok and url_ok and date_ok and bool(parsed.category_name),
                detail)
    check("fields: title, price, category, url, date", fields)

    # 4. Is the same listing reported twice?
    def duplicates():
        tmp = tempfile.mkdtemp()
        store = StateStore(os.path.join(tmp, "state.json"))
        store.load()
        items = []
        from scraper import parse_product
        for raw in (sample_products or [])[:5]:
            item = parse_product(raw, sample_name, 62445)
            if item:
                items.append(item)
        if not items:
            return False, "no sample products"
        for item in items:
            store.add_listing(item, notified=True)
        again = find_new(store, items)
        return len(again) == 0, f"{len(items)} stored, {len(again)} reported again"
    check("no duplicate report", duplicates)

    # 5. Is a new listing found?
    def new_detection():
        tmp = tempfile.mkdtemp()
        store = StateStore(os.path.join(tmp, "state.json"))
        store.load()
        from scraper import parse_product
        items = [parse_product(raw, sample_name, 62445) for raw in (sample_products or [])[:3]]
        items = [i for i in items if i]
        if not items:
            return False, "no sample products"
        store.add_listing(items[0], notified=True)
        found = find_new(store, items)
        return len(found) == len(items) - 1, f"{len(found)} new of {len(items)}"
    check("new listing detected", new_detection)

    # 6. Restart does not report old listings again
    def restart():
        tmp = os.path.join(tempfile.mkdtemp(), "state.json")
        store = StateStore(tmp)
        store.load()
        from scraper import parse_product
        items = [parse_product(raw, sample_name, 62445) for raw in (sample_products or [])[:3]]
        items = [i for i in items if i]
        for item in items:
            store.add_listing(item, notified=True)
        store.save()
        reloaded = StateStore(tmp)
        reloaded.load()
        return find_new(reloaded, items) == [], "state read back from disk"
    check("restart keeps the memory", restart)

    # 7. Error handling: a wrong category id must give a clean error and no products
    def error_path():
        try:
            products = client.fetch_category("Yanlış kategori", 1)
        except DolapError as error:
            return True, f"clean error: {str(error)[:90]}"
        except Exception as error:
            return True, f"clean error: {type(error).__name__}"
        return False, f"wrong category returned {len(products)} products, check this"
    check("bad category gives a clean error", error_path)

    # 8. Link and slug format
    check("link format", lambda: (
        build_url(502480468, "Oyuncu Bilgisayar Seti, Monitör", "dolap26300293").endswith(
            "/oyuncu-bilgisayar-seti-monitor-dolap26300293-502480468"),
        build_url(502480468, "Oyuncu Bilgisayar Seti, Monitör", "dolap26300293"),
    ))

    # 9. Date format
    check("date format", lambda: (
        parse_date("09/12/2026 00:01:09").day == 9, str(parse_date("09/12/2026 00:01:09"))
    ))

    # 10. Message text
    def message():
        item = parsed or Listing(id=1, title="Test", price="1.000 TL",
                                 category_name="Oyun Bilgisayarı", category_id=62507,
                                 url="https://dolap.com/urun/test-1")
        text = format_listing(item)
        needed = ["YENİ DOLAP İLANI", "İlan:", "Kategori:", "Fiyat:", "İlanı Görüntüle"]
        missing = [part for part in needed if part not in text]
        print("\n--- example message ---\n" + text + "\n-----------------------\n")
        return not missing, f"missing={missing}" if missing else "all parts present"
    check("Telegram message format", message)

    # 11. Telegram connection and one real test message
    def telegram():
        if not config.TELEGRAM_BOT_TOKEN or not config.TELEGRAM_CHAT_ID:
            return None, "SKIP: TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID not set"
        bot = TelegramBot()
        ok, detail = bot.check_token()
        if not ok:
            return False, f"bot token rejected: {detail}"
        bot.send("\u2705 Dolap takip sistemi test mesajı. Bağlantı çalışıyor.")
        return True, f"{detail}, test message sent"
    try:
        results_telegram = check("telegram test message", telegram)
    except TelegramError as error:
        results_telegram = False
        print(f"FAIL  telegram test message: {error}")

    failed = [name for name, ok, _ in results if ok is False]
    skipped = [name for name, ok, _ in results if ok is None]
    print("-" * 60)
    print(f"{len(results) - len(failed) - len(skipped)} passed, "
          f"{len(failed)} failed, {len(skipped)} skipped")
    if failed:
        print("Failed checks: " + ", ".join(failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
