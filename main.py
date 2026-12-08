"""One tracking run: read three Dolap categories, report new listings to Telegram.

Exit codes:
  0  at least one category worked
  1  every category failed
  2  settings are missing
"""

import logging
import os
import sys
from logging.handlers import RotatingFileHandler

import config
from database import StateStore
from scraper import DolapBlocked, DolapClient, DolapError, is_recent
from telegram_bot import TelegramBot, TelegramError, format_start_message


def setup_logging() -> None:
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s",
                                 "%Y-%m-%d %H:%M:%S")

    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(formatter)
    root.addHandler(console)

    try:
        folder = os.path.dirname(config.LOG_FILE)
        if folder:
            os.makedirs(folder, exist_ok=True)
        file_handler = RotatingFileHandler(
            config.LOG_FILE, maxBytes=1_000_000, backupCount=2, encoding="utf-8"
        )
        file_handler.setFormatter(formatter)
        root.addHandler(file_handler)
    except OSError as error:
        root.warning("Cannot write the log file: %s", error)


log = logging.getLogger("main")


def find_new(store: StateStore, listings) -> list:
    """Listings we have never stored. The product id is the identity."""
    return [item for item in listings if not store.knows(item.id)]


def notify(bot: TelegramBot, store: StateStore, listing) -> bool:
    """Send one message. On failure keep it in the state for the next run."""
    from telegram_bot import format_listing

    text = format_listing(listing)
    try:
        bot.send(text)
    except TelegramError as error:
        log.error("Telegram error for listing %s: %s", listing.id, error)
        store.add_pending(listing.id, text, listing.category_name)
        store.record_error("telegram", f"listing {listing.id}: {error}")
        return False
    store.remove_pending(listing.id)
    store.mark_notified(listing.id)
    return True


def flush_pending(bot: TelegramBot, store: StateStore) -> None:
    """Try again to send messages that failed in an earlier run."""
    pending = list(store.pending())
    if not pending:
        return
    log.info("Retrying %s pending Telegram message(s).", len(pending))
    for item in pending:
        try:
            bot.send(item["text"])
        except TelegramError as error:
            log.error("Pending message %s still fails: %s", item["id"], error)
            store.fail_pending(item["id"], str(error))
        else:
            store.remove_pending(item["id"])
            store.mark_notified(item["id"])
            log.info("Pending message %s is now sent.", item["id"])


def process_category(client: DolapClient, store: StateStore, bot: TelegramBot,
                     category_name: str, category_id: int, baseline: bool) -> dict:
    """Read one category and report its new listings. Never raises."""
    result = {"category": category_name, "id": category_id, "found": 0,
              "new": 0, "sent": 0, "failed": 0, "error": None}
    try:
        listings = client.fetch_category(category_name, category_id)
    except DolapBlocked as error:
        result["error"] = str(error)
        log.error("%s: access refused: %s", category_name, error)
        store.record_error(category_name, str(error))
        store.set_category_run(category_id, 0, 0, str(error))
        return result
    except DolapError as error:
        result["error"] = str(error)
        log.error("%s: Dolap error: %s", category_name, error)
        store.record_error(category_name, str(error))
        store.set_category_run(category_id, 0, 0, str(error))
        return result
    except Exception as error:  # unexpected: keep the other categories alive
        result["error"] = f"{type(error).__name__}: {error}"
        log.exception("%s: unexpected error", category_name)
        store.record_error(category_name, result["error"])
        store.set_category_run(category_id, 0, 0, result["error"])
        return result

    result["found"] = len(listings)

    if baseline:
        for listing in listings:
            store.add_listing(listing, notified=False)
        log.info("%s: baseline. %s listings stored, no message sent.",
                 category_name, len(listings))
        store.set_category_run(category_id, len(listings), 0)
        return result

    new_listings = find_new(store, listings)
    if not new_listings:
        log.info("%s: no new listing.", category_name)
        store.set_category_run(category_id, len(listings), 0)
        return result

    # Oldest first, so the chat reads in time order.
    new_listings.sort(key=lambda item: (item.created_at or 0, item.id))
    log.info("%s: %s new listing(s).", category_name, len(new_listings))
    result["new"] = len(new_listings)

    for listing in new_listings:
        store.add_listing(listing, notified=False)
        if not is_recent(listing):
            log.info("%s: %s is older than %s hours, stored without a message.",
                     category_name, listing.id, config.MAX_ITEM_AGE_HOURS)
            store.mark_notified(listing.id)
            continue
        if notify(bot, store, listing):
            result["sent"] += 1
        else:
            result["failed"] += 1

    store.set_category_run(category_id, len(listings), result["new"])
    return result


def main() -> int:
    setup_logging()
    log.info("=== Dolap tracker run starts ===")

    missing = config.missing_settings()
    if missing and not config.DRY_RUN:
        log.error("Missing settings: %s. Add them as GitHub Secrets "
                  "(TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID).", ", ".join(missing))
        return 2

    store = StateStore(config.STATE_FILE)
    had_state = store.load()
    baseline = not had_state or store.count() == 0

    client = DolapClient()
    bot = TelegramBot()

    if not baseline:
        flush_pending(bot, store)

    results = []
    for index, (name, category_id) in enumerate(config.CATEGORIES):
        if index:
            import time
            time.sleep(config.CATEGORY_DELAY_SECONDS)
        results.append(
            process_category(client, store, bot, name, category_id, baseline)
        )

    if baseline:
        total_known = store.count()
        try:
            bot.send(format_start_message(total_known))
        except TelegramError as error:
            log.error("Could not send the start message: %s", error)
            store.record_error("start message", str(error))

    store.prune(config.STATE_KEEP_DAYS)
    store.save()

    ok = [r for r in results if not r["error"]]
    log.info("=== Run finished: %s/%s categories ok, %s new, %s sent, %s failed ===",
             len(ok), len(results),
             sum(r["new"] for r in results),
             sum(r["sent"] for r in results),
             sum(r["failed"] for r in results))
    for item in results:
        if item["error"]:
            log.warning("Failed category: %s (%s)", item["category"], item["error"])

    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
