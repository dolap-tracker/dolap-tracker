"""Send messages to Telegram with the Bot API.

Needs two settings:
  TELEGRAM_BOT_TOKEN  from @BotFather
  TELEGRAM_CHAT_ID    your own numeric id, or a group id

A message that cannot be sent is kept in the state file and tried again on the
next run (see main.py).
"""

import html
import logging
import time

import requests

import config

log = logging.getLogger(__name__)

API = "https://api.telegram.org/bot{token}/{method}"


class TelegramError(Exception):
    """A message could not be sent."""


class TelegramBot:
    def __init__(self, token: str = None, chat_id: str = None, dry_run: bool = None):
        self.token = token if token is not None else config.TELEGRAM_BOT_TOKEN
        self.chat_id = chat_id if chat_id is not None else config.TELEGRAM_CHAT_ID
        self.dry_run = config.DRY_RUN if dry_run is None else dry_run

    # -- public --------------------------------------------------------------
    def send(self, text: str, retries: int = None) -> bool:
        """Send one message. Returns True when Telegram accepted it."""
        if self.dry_run:
            log.info("[DRY RUN] Telegram message:\n%s", text)
            return True

        if not self.token or not self.chat_id:
            raise TelegramError("TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID is not set")

        attempts = retries or config.HTTP_RETRIES
        last_error = ""
        for attempt in range(1, attempts + 1):
            try:
                response = requests.post(
                    API.format(token=self.token, method="sendMessage"),
                    json={
                        "chat_id": self.chat_id,
                        "text": text,
                        "parse_mode": "HTML",
                        "disable_web_page_preview": False,
                    },
                    timeout=config.REQUEST_TIMEOUT,
                )
            except requests.RequestException as error:
                last_error = f"{type(error).__name__}: {error}"
                log.warning("Telegram connection problem (try %s/%s): %s",
                            attempt, attempts, error)
            else:
                if response.status_code == 200:
                    log.info("Telegram message sent (%s characters).", len(text))
                    return True

                payload = {}
                try:
                    payload = response.json()
                except ValueError:
                    pass
                description = payload.get("description", response.text[:200])
                last_error = f"HTTP {response.status_code}: {description}"

                if response.status_code == 429:
                    wait = int(payload.get("parameters", {}).get("retry_after", 5))
                    log.warning("Telegram rate limit. Wait %s seconds.", wait)
                    time.sleep(min(wait, 60))
                    continue
                if response.status_code == 400:
                    # Bad request: a retry will not help (wrong chat id, bad HTML).
                    raise TelegramError(last_error)

            if attempt < attempts:
                time.sleep(config.RETRY_BACKOFF_SECONDS * attempt)

        raise TelegramError(last_error or "Telegram did not accept the message")

    def send_listing(self, listing) -> bool:
        return self.send(format_listing(listing))

    def check_token(self) -> bool:
        """Ask Telegram who we are. Used by the self test."""
        if self.dry_run:
            return True, "dry run"
        try:
            response = requests.get(
                API.format(token=self.token, method="getMe"), timeout=config.REQUEST_TIMEOUT
            )
        except requests.RequestException as error:
            return False, f"{type(error).__name__}: {error}"
        if response.status_code != 200:
            return False, f"HTTP {response.status_code}: {response.text[:150]}"
        name = response.json().get("result", {}).get("username", "?")
        return True, f"bot @{name}"


def format_listing(listing) -> str:
    """The message the user asked for, in Turkish."""
    title = html.escape(listing.title or "-")
    category = html.escape(listing.category_name or "-")
    price = html.escape(listing.price or "Fiyat yok")
    url = html.escape(listing.url or "")
    lines = [
        "\U0001F5A5\uFE0F <b>YENİ DOLAP İLANI!</b>",
        f"\U0001F4CC İlan: {title}",
        f"\U0001F4C2 Kategori: {category}",
        f"\U0001F4B0 Fiyat: {price}",
    ]
    if listing.created_at:
        lines.append(f"\U0001F551 Yayın: {listing.created_at.strftime('%d.%m.%Y %H:%M')}")
    lines.append(f"\U0001F517 <a href=\"{url}\">İlanı Görüntüle</a>")
    return "\n".join(lines)


def format_start_message(known: int) -> str:
    return (
        "\u2705 <b>Dolap takip sistemi başladı.</b>\n"
        "İlk çalışma tamamlandı.\n"
        f"Kaydedilen ilan sayısı: {known}\n"
        "Bundan sonra yeni ilanlar için bildirim gelecek."
    )
