"""All settings for the tracker.

Every value comes from an environment variable, so the code holds no secrets.
Local use: copy .env.example to .env and load it, or export the variables.
GitHub Actions use: Repository -> Settings -> Secrets and variables -> Actions.
"""

import os

# ---------------------------------------------------------------------------
# Dolap categories to watch: (display name, Dolap category id)
# The ids are real Dolap category ids, read from the public Dolap app API.
#   Masaüstü Bilgisayar   62445
#   Bilgisayar Bileşenleri 62440
#   Oyun Bilgisayarı      62507
# ---------------------------------------------------------------------------
DEFAULT_CATEGORIES = [
    ("Masaüstü Bilgisayar", 62445),
    ("Bilgisayar Bileşenleri", 62440),
    ("Oyun Bilgisayarı", 62507),
]


def _env(name: str, default: str = "") -> str:
    return (os.getenv(name) or "").strip() or default


def _env_int(name: str, default: int) -> int:
    try:
        return int(_env(name, str(default)))
    except ValueError:
        return default


def _env_bool(name: str, default: bool = False) -> bool:
    value = _env(name, "1" if default else "0").lower()
    return value in ("1", "true", "yes", "on")


def _load_categories():
    """CATEGORIES="Name:id,Name:id" replaces the default list."""
    raw = _env("CATEGORIES")
    if not raw:
        return list(DEFAULT_CATEGORIES)

    categories = []
    for part in raw.split(","):
        name, _, cat_id = part.rpartition(":")
        name, cat_id = name.strip(), cat_id.strip()
        if name and cat_id.isdigit():
            categories.append((name, int(cat_id)))
    return categories or list(DEFAULT_CATEGORIES)


# --- Telegram --------------------------------------------------------------
TELEGRAM_BOT_TOKEN = _env("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = _env("TELEGRAM_CHAT_ID")

# --- Categories ------------------------------------------------------------
CATEGORIES = _load_categories()

# --- Dolap data source -----------------------------------------------------
DOLAP_API_URL = "https://api.dolap.com/search"
DOLAP_PRODUCT_URL = "https://api.dolap.com/product/{id}"

# The public Dolap web site is behind Cloudflare and answers 403 to scripts.
# The app JSON API answers normal requests. It wants these app headers.
# They identify the Dolap mobile client, not a user account.
DOLAP_HEADERS = {
    "Accept": "*/*",
    "Accept-Language": "tr-tr",
    "User-Agent": "dolap/2 CFNetwork/1325.0.1 Darwin/21.1.0",
    "appversion": "253",
    "appplatform": "ios",
    "Content-Type": "application/json",
    "CategoryGroup": "WOMAN",
}

PAGE_SIZE = _env_int("PAGE_SIZE", 100)          # products per page (1..200)
MAX_PAGES = _env_int("MAX_PAGES", 3)            # pages read per category
REQUEST_TIMEOUT = _env_int("REQUEST_TIMEOUT", 30)  # seconds
HTTP_RETRIES = _env_int("HTTP_RETRIES", 3)
RETRY_BACKOFF_SECONDS = _env_int("RETRY_BACKOFF_SECONDS", 5)
CATEGORY_DELAY_SECONDS = _env_int("CATEGORY_DELAY_SECONDS", 3)

# Link format of a Dolap product page, seen in public search results:
# https://dolap.com/urun/<title-slug>-<seller-nick>-<id>
URL_TEMPLATE = _env("URL_TEMPLATE", "https://dolap.com/urun/{slug}-{seller}-{id}")

# A listing older than this is not reported (protects against old items that
# suddenly show up in the list).
MAX_ITEM_AGE_HOURS = _env_int("MAX_ITEM_AGE_HOURS", 48)

# --- State -----------------------------------------------------------------
STATE_FILE = _env("STATE_FILE", "state/state.json")
LOG_FILE = _env("LOG_FILE", "logs/tracker.log")
STATE_KEEP_DAYS = _env_int("STATE_KEEP_DAYS", 30)

# --- Behaviour -------------------------------------------------------------
DRY_RUN = _env_bool("DRY_RUN", False)  # print messages, do not send them


def missing_settings():
    """Return the names of required settings that are not set."""
    missing = []
    if not TELEGRAM_BOT_TOKEN:
        missing.append("TELEGRAM_BOT_TOKEN")
    if not TELEGRAM_CHAT_ID:
        missing.append("TELEGRAM_CHAT_ID")
    return missing
