"""Permanent memory of the tracker.

File: state/state.json (one JSON file, written in a safe way).

Why a file in the repository and not the GitHub Actions cache:
  * The Actions cache is removed after 7 days without use and can be cleared at
    any time. It is a cache, not storage.
  * A file in the repository stays there. The workflow writes it back with a
    normal git commit, so the memory is also in the git history.
  * A file is simple to look at, and needs no database service.

Content:
  listings      every known product, keyed by product id
  pending       Telegram messages that still must be sent
  categories    last run time per category
  errors        the last errors, for quick checks
"""

import json
import logging
import os
from datetime import datetime, timedelta

log = logging.getLogger(__name__)

STATE_VERSION = 1


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class StateStore:
    def __init__(self, path: str):
        self.path = path
        self.data = {
            "version": STATE_VERSION,
            "last_run": None,
            "categories": {},
            "listings": {},
            "pending": [],
            "errors": [],
        }
        self.loaded_from_disk = False

    # -- reading and writing -------------------------------------------------
    def load(self) -> bool:
        """Read the state file. Returns False when the file is missing or broken."""
        if not os.path.exists(self.path):
            log.info("No state file yet (%s). This is the first run.", self.path)
            return False

        try:
            with open(self.path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError) as error:
            backup = f"{self.path}.broken"
            log.error("State file is not readable (%s). Copy to %s and start clean.",
                      error, backup)
            try:
                os.replace(self.path, backup)
            except OSError:
                pass
            return False

        if not isinstance(data, dict) or "listings" not in data:
            log.error("State file has a wrong shape. Start clean.")
            return False

        data.setdefault("categories", {})
        data.setdefault("pending", [])
        data.setdefault("errors", [])
        self.data = data
        self.loaded_from_disk = True
        log.info("State loaded: %s known listings, %s pending messages.",
                 len(self.data["listings"]), len(self.data["pending"]))
        return True

    def save(self) -> None:
        folder = os.path.dirname(self.path)
        if folder:
            os.makedirs(folder, exist_ok=True)
        self.data["last_run"] = _now()
        tmp_path = f"{self.path}.tmp"
        with open(tmp_path, "w", encoding="utf-8") as handle:
            json.dump(self.data, handle, ensure_ascii=False, indent=1, sort_keys=True)
            handle.write("\n")
        os.replace(tmp_path, self.path)
        log.info("State saved: %s known listings, %s pending messages.",
                 len(self.data["listings"]), len(self.data["pending"]))

    # -- listings ------------------------------------------------------------
    def knows(self, product_id) -> bool:
        return str(product_id) in self.data["listings"]

    def add_listing(self, listing, notified: bool = False) -> None:
        record = listing.to_state()
        record["first_seen"] = _now()
        record["notified"] = notified
        self.data["listings"][str(listing.id)] = record

    def mark_notified(self, product_id) -> None:
        record = self.data["listings"].get(str(product_id))
        if record:
            record["notified"] = True

    def count(self) -> int:
        return len(self.data["listings"])

    # -- pending Telegram messages ------------------------------------------
    def add_pending(self, listing_id: int, text: str, category: str) -> None:
        for item in self.data["pending"]:
            if item["id"] == listing_id:
                return
        self.data["pending"].append(
            {
                "id": listing_id,
                "category": category,
                "text": text,
                "created_at": _now(),
                "attempts": 0,
                "last_error": None,
            }
        )

    def pending(self) -> list:
        return self.data["pending"]

    def remove_pending(self, listing_id: int) -> None:
        self.data["pending"] = [p for p in self.data["pending"] if p["id"] != listing_id]

    def fail_pending(self, listing_id: int, error: str) -> None:
        for item in self.data["pending"]:
            if item["id"] == listing_id:
                item["attempts"] = int(item.get("attempts", 0)) + 1
                item["last_error"] = error[:300]
                return

    # -- categories ----------------------------------------------------------
    def category_state(self, category_id: int) -> dict:
        return self.data["categories"].setdefault(str(category_id), {})

    def set_category_run(self, category_id: int, found: int, new: int, error: str = None) -> None:
        state = self.category_state(category_id)
        state["last_run"] = _now()
        state["last_found"] = found
        state["last_new"] = new
        state["last_error"] = error
        state["ok"] = error is None

    # -- errors --------------------------------------------------------------
    def record_error(self, where: str, message: str) -> None:
        self.data["errors"].append({"at": _now(), "where": where, "message": message[:500]})
        self.data["errors"] = self.data["errors"][-20:]

    # -- clean up ------------------------------------------------------------
    def prune(self, keep_days: int) -> int:
        """Remove old listings so the file stays small."""
        if keep_days <= 0:
            return 0
        limit = datetime.now() - timedelta(days=keep_days)
        removed = 0
        for key, record in list(self.data["listings"].items()):
            if str(record.get("id")) in {str(p["id"]) for p in self.data["pending"]}:
                continue  # never forget a listing that still needs a message
            seen = record.get("first_seen")
            try:
                when = datetime.fromisoformat(seen) if seen else None
            except ValueError:
                when = None
            if when and when < limit:
                del self.data["listings"][key]
                removed += 1
        if removed:
            log.info("Cleaned up %s old listings from the state.", removed)
        return removed
