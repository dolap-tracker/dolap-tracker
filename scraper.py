"""Read new listings from the public Dolap app JSON API.

Why this API: the Dolap web pages (dolap.com) answer HTTP 403 to scripts
(Cloudflare). The JSON API that the Dolap mobile app uses answers normal
requests, needs no login and no CAPTCHA. We send the app headers and read the
newest products of one category.

API used: POST https://api.dolap.com/search
Body:     {"categoryId": 62445, "page": 0, "size": 100,
           "sortField": "ID", "ascending": false,
           "showSoldItems": false, "clearFilter": true, "aggregation": false}
Answer:   {"products": [...], "pagingModel": {"totalCount": ...}}
Order:    newest first (checked against createdDate on 09.12.2026).
"""

import logging
import time
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional

from curl_cffi import requests as cffi_requests

import config

log = logging.getLogger(__name__)

DATE_FORMAT = "%d/%m/%Y %H:%M:%S"

# Turkish letters -> ASCII, so the slug looks like the real Dolap URL.
_TURKISH_MAP = str.maketrans(
    {
        "ç": "c", "Ç": "c", "ğ": "g", "Ğ": "g", "ı": "i", "İ": "i",
        "ö": "o", "Ö": "o", "ş": "s", "Ş": "s", "ü": "u", "Ü": "u",
        "â": "a", "î": "i", "û": "u",
    }
)


class DolapError(Exception):
    """Base error for the Dolap data source."""


class DolapBlocked(DolapError):
    """Dolap refused the request (HTTP 401/403). Do not retry in a loop."""


class DolapHttpError(DolapError):
    """Dolap answered with an unexpected HTTP status."""


class DolapSchemaError(DolapError):
    """Dolap answered, but the data did not look like a product list."""


@dataclass
class Listing:
    id: int
    title: str
    price: str
    category_name: str
    category_id: int
    url: str
    seller: str = ""
    created_at: Optional[datetime] = None
    image: str = ""
    raw_category: str = ""
    extra: dict = field(default_factory=dict)

    def to_state(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "price": self.price,
            "category": self.category_name,
            "category_id": self.category_id,
            "url": self.url,
            "seller": self.seller,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "image": self.image,
        }


def slugify(text: str, limit: int = 60) -> str:
    """Make a Dolap style slug: 'İpekyol Mürdüm Pantolon' -> 'ipekyol-murdum-pantolon'."""
    text = (text or "").translate(_TURKISH_MAP)
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    out = []
    for char in text.lower():
        if char.isalnum():
            out.append(char)
        elif out and out[-1] != "-":
            out.append("-")
    return "".join(out).strip("-")[:limit].strip("-")


def build_url(product_id: int, title: str, seller: str) -> str:
    """Build the product page link. The id at the end identifies the product."""
    return config.URL_TEMPLATE.format(
        id=product_id,
        slug=slugify(title) or "urun",
        seller=slugify(seller, 40) or "dolap",
    )


def parse_date(value) -> Optional[datetime]:
    """Dolap sends '09/12/2026 00:01:09' (day/month/year, Istanbul time)."""
    if not value or not isinstance(value, str):
        return None
    try:
        return datetime.strptime(value.strip(), DATE_FORMAT)
    except ValueError:
        log.warning("Cannot read a date: %r", value)
        return None


def _price_text(value) -> str:
    """Dolap sends the price as '23.000'. Show it as '23.000 TL'."""
    if value is None or value == "":
        return "Fiyat yok"
    text = str(value).strip()
    if text.upper().endswith("TL"):
        return text
    return f"{text} TL"


def _category_of(product: dict, fallback_name: str, fallback_id: int):
    """Return (name, id, raw) for the product. Falls back to the watched category."""
    category = product.get("category") or {}
    name = (category.get("title") or "").strip()
    cat_id = category.get("id") or fallback_id
    raw = " > ".join(
        c.get("title", "") for c in reversed(product.get("categories") or []) if c.get("title")
    )
    if not name:
        log.warning("Product %s has no category, using %s", product.get("id"), fallback_name)
        return fallback_name, fallback_id, raw
    return name, int(cat_id), raw or name


def parse_product(product: dict, category_name: str, category_id: int) -> Optional[Listing]:
    """Turn one API product into a Listing. Returns None if data is unusable."""
    product_id = product.get("id")
    title = (product.get("title") or "").strip()
    if not product_id or not title:
        log.warning("Skipping a product without id or title: %r", product.get("id"))
        return None

    seller = ""
    owner = product.get("owner")
    if isinstance(owner, dict):
        seller = owner.get("nickname") or owner.get("name") or ""
    seller = seller or f"dolap{product.get('ownerId', '')}".strip()

    name, cat_id, raw_cat = _category_of(product, category_name, category_id)
    images = product.get("images") or []
    image = ""
    if images:
        first = images[0]
        image = first.get("url", "") if isinstance(first, dict) else str(first)

    return Listing(
        id=int(product_id),
        title=title,
        price=_price_text(product.get("price")),
        category_name=name,
        category_id=cat_id,
        url=build_url(int(product_id), title, seller),
        seller=seller,
        created_at=parse_date(product.get("createdDate")),
        image=image,
        raw_category=raw_cat,
    )


class DolapClient:
    """Small client for the Dolap search API with retries and clear errors."""

    def __init__(self, session=None):
        self.session = session or cffi_requests.Session(impersonate="chrome")

    def _post(self, body: dict) -> dict:
        last_error = None
        for attempt in range(1, config.HTTP_RETRIES + 1):
            try:
                response = self.session.post(
                    config.DOLAP_API_URL,
                    json=body,
                    headers=config.DOLAP_HEADERS,
                    timeout=config.REQUEST_TIMEOUT,
                )
            except Exception as error:  # network, DNS, timeout
                last_error = DolapError(f"Connection problem: {type(error).__name__}: {error}")
                log.warning("Request failed (try %s/%s): %s", attempt, config.HTTP_RETRIES, error)
            else:
                if response.status_code == 200:
                    try:
                        return response.json()
                    except ValueError as error:
                        raise DolapSchemaError(f"Answer is not JSON: {error}") from error
                if response.status_code in (401, 403):
                    raise DolapBlocked(
                        f"Dolap refused access (HTTP {response.status_code}). "
                        "The app API headers may have changed."
                    )
                if response.status_code == 429:
                    last_error = DolapHttpError("Dolap says: too many requests (429)")
                    log.warning("Rate limited by Dolap, slow down (try %s)", attempt)
                else:
                    last_error = DolapHttpError(
                        f"Unexpected HTTP {response.status_code}: {response.text[:200]}"
                    )
                    log.warning("Unexpected answer (try %s): HTTP %s", attempt, response.status_code)

            if attempt < config.HTTP_RETRIES:
                time.sleep(config.RETRY_BACKOFF_SECONDS * attempt)

        raise last_error or DolapError("Unknown Dolap error")

    def fetch_page(self, category_id: int, page: int, size: int = None) -> dict:
        body = {
            "categoryId": category_id,
            "page": page,
            "size": size or config.PAGE_SIZE,
            "sortField": "ID",
            "ascending": False,
            "showSoldItems": False,
            "clearFilter": True,
            "aggregation": False,
        }
        data = self._post(body)
        if not isinstance(data, dict) or "products" not in data:
            raise DolapSchemaError("Answer has no 'products' field. The API changed.")
        return data

    def fetch_category(self, category_name: str, category_id: int) -> list:
        """Read the newest pages of one category, newest listing first."""
        listings = []
        seen_ids = set()

        for page in range(config.MAX_PAGES):
            data = self.fetch_page(category_id, page)
            products = data.get("products") or []
            if not products:
                log.info("%s: page %s is empty, stop", category_name, page)
                break

            page_listings = [parse_product(p, category_name, category_id) for p in products]
            page_listings = [item for item in page_listings if item]

            # Products from other categories can slip in; keep only our subtree.
            kept = []
            for product, item in zip(products, page_listings):
                id_path = {c.get("id") for c in (product.get("categories") or [])}
                if category_id in id_path or item.category_id == category_id:
                    kept.append(item)
                else:
                    log.debug("%s: skip %s (%s)", category_name, item.id, item.category_name)

            for item in kept:
                if item.id not in seen_ids:
                    seen_ids.add(item.id)
                    listings.append(item)

            total = (data.get("pagingModel") or {}).get("totalCount")
            log.info("%s: page %s -> %s products (%s total in category)",
                     category_name, page, len(kept), total)

            # A wrong category id makes Dolap answer with the whole catalog.
            # Stop here instead of reporting foreign products.
            if page == 0 and not kept and products:
                raise DolapSchemaError(
                    f"Category {category_id} returned no product from that category. "
                    "The category id is wrong or Dolap changed the answer."
                )

            if len(products) < (config.PAGE_SIZE - 1):
                break
            if page + 1 < config.MAX_PAGES:
                time.sleep(config.CATEGORY_DELAY_SECONDS)

        return listings

    def fetch_product(self, product_id: int) -> dict:
        """Read one product in detail. Used by the self test."""
        response = self.session.get(
            config.DOLAP_PRODUCT_URL.format(id=product_id),
            headers=config.DOLAP_HEADERS,
            timeout=config.REQUEST_TIMEOUT,
        )
        if response.status_code in (401, 403):
            raise DolapBlocked(f"Dolap refused access (HTTP {response.status_code})")
        if response.status_code != 200:
            raise DolapHttpError(f"Unexpected HTTP {response.status_code}")
        return response.json()


def is_recent(listing: Listing, max_age_hours: int = None) -> bool:
    """True when the listing is new enough to report."""
    if listing.created_at is None:
        return True  # no date: better to report than to miss it
    limit = datetime.now() - timedelta(hours=max_age_hours or config.MAX_ITEM_AGE_HOURS)
    return listing.created_at >= limit
