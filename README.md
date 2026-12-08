# Dolap Tracker — new computer listings to Telegram

This project watches three Dolap categories and sends a Telegram message for
every new listing. It runs on GitHub Actions. Your computer can stay off.

Categories:
- Masaüstü Bilgisayar (id 62445)
- Bilgisayar Bileşenleri (id 62440)
- Oyun Bilgisayarı (id 62507)

## 1. What was checked and what was not

Checked on 8 December 2026, against the live site:

| Item | Result |
|---|---|
| `dolap.com` web pages | **HTTP 403, Cloudflare block.** Not usable. |
| `api.dolap.com/search` (app JSON API) | **Works.** No login, no CAPTCHA. Returns products as JSON. |
| Category filter for the three categories | Works. Every returned product is inside the category. |
| Newest-first order | Works (checked against `createdDate`). |
| Title, price, date, seller fields | Read correctly. |
| Page size | Up to 200 products per request. |
| Product link | `https://dolap.com/urun/<title-slug>-<seller>-<id>` — this pattern comes from public Dolap pages. **The link itself could not be opened from here** (the same 403 block). |
| Telegram send | **Not tested with a real bot token.** The code path was tested with a fake token: the message was queued and sent on the next run. |

The web pages of Dolap block scripts. This project does **not** try to pass a
block, a CAPTCHA or a login. It uses the JSON API that the Dolap mobile app
calls. That API is public but unofficial: Dolap can change or close it.

## 2. How it works

1. GitHub Actions starts `main.py` on a schedule.
2. For each category it asks the Dolap API for the newest products
   (`POST https://api.dolap.com/search`, newest first, up to 3 pages of 100).
3. It compares the product ids with `state/state.json`.
4. Every unknown id becomes a Telegram message (Turkish, one message each).
5. The workflow commits `state/state.json` back to the repository. That file is
   the memory: a restart never reports an old listing again.
6. A message that Telegram refuses is written to `pending` in the same file and
   sent again on the next run.

Why a state file in git and not the Actions cache: the cache is deleted after
7 days without use and can be cleared at any time. A committed file stays, and
you can read it.

First run: it stores the newest ~300 products per category and sends one
"system started" message. It does not send old listings.

## 3. Files

```
dolap-tracker/
├── main.py                     one tracking run
├── scraper.py                  Dolap API client and parsing
├── telegram_bot.py             Telegram send and message format
├── database.py                 state file (memory)
├── config.py                   settings from environment variables
├── selftest.py                 checks, including one real Telegram test message
├── requirements.txt            two libraries
├── README.md                   this file
├── .github/workflows/
│   ├── tracker.yml             the schedule (every 5 minutes)
│   └── selftest.yml            manual test run
└── state/state.json            created by the first run
```

## 4. Setup, step by step

### Step 1 — Make the Telegram bot

1. Open Telegram and search for **@BotFather**.
2. Send `/newbot`.
3. Give a name (for example `Dolap Takip`) and a username that ends with `bot`
   (for example `dolap_takip_2026_bot`).
4. BotFather answers with a token like `1234567890:AAE...`. Copy it. This is
   `TELEGRAM_BOT_TOKEN`. Keep it secret.
5. Open your new bot and press **Start**. A bot cannot write to you before you
   write to it.

### Step 2 — Find your chat id

1. Search for **@userinfobot** in Telegram and press **Start**.
2. It shows `Id: 123456789`. This number is `TELEGRAM_CHAT_ID`.

Another way: open this address in a browser after you wrote to your bot:
`https://api.telegram.org/bot<YOUR_TOKEN>/getUpdates`
Look for `"chat":{"id":123456789`.

### Step 3 — Make the GitHub repository

1. Open <https://github.com> and make a free account.
2. Press **+** (top right) → **New repository**.
3. Name: `dolap-tracker`. Choose **Public** and press **Create repository**.
   - Public = no limit on Actions minutes.
   - Private also works, but the free plan gives 2,000 minutes per month. This
     job needs about 300–400 minutes per day, so a private repository stops
     after about 5–6 days.
4. Press **uploading an existing file**.
5. Drag the **contents** of the `dolap-tracker` folder into the page. Keep the
   folders: `.github/workflows` must stay a folder with `tracker.yml` and
   `selftest.yml` inside.
6. Press **Commit changes**.

### Step 4 — Add the two secrets

1. In the repository, open **Settings** → **Secrets and variables** →
   **Actions**.
2. Press **New repository secret**.
   - Name `TELEGRAM_BOT_TOKEN`, value: the token from Step 1.
3. Press **New repository secret** again.
   - Name `TELEGRAM_CHAT_ID`, value: the number from Step 2.
4. Never put these values in a file.

### Step 5 — Turn on Actions

1. Open the **Actions** tab. Press **I understand my workflows, go ahead and
   enable them** if you see that button.
2. Left side: **Dolap Tracker Self Test** → **Run workflow** → **Run workflow**.
3. Open the run and the `selftest` job. You must see `PASS` lines.
   - `SKIP telegram test message` means a secret is missing.
   - The last check sends a real test message to your Telegram.

### Step 6 — Start the tracker

1. **Actions** → **Dolap Tracker** → **Run workflow**.
2. After 1–2 minutes you get the message "Dolap takip sistemi başladı" in
   Telegram. This means the memory is built and the bot works.
3. From now on GitHub starts the job by itself, about every 5 minutes.

### Step 7 — Check that it runs

- **Actions** tab → a new run every few minutes, green tick.
- Repository page → `state` folder → `state.json` gets a new commit
  `state: update [skip ci]` after each run.
- New listing → a Telegram message with title, category, price and link.

## 5. Limits — read this

- **5 minutes is a target, not a promise.** GitHub's scheduler is best effort.
  In practice jobs start with a delay of 5–20 minutes, and a slot can be
  skipped. Dolap is checked when the job starts, nothing more.
- **Minutes.** A public repository has no Actions minute limit. A private one
  uses the free 2,000 minutes per month.
- **Many commits.** Each run commits `state/state.json`. That is about 200–280
  commits per day. This also keeps the repository "active", which stops GitHub
  from disabling the schedule after 60 days of no activity.
- **Unofficial source.** The Dolap app API can change without notice. If it
  changes, the log shows `Dolap refused access` or `The API changed`, and the
  self test fails. The web pages are Cloudflare-protected; this project does
  not try to pass that block.
- **Be fair.** The job makes 3 requests per category run and stops. Do not lower
  the interval below 5 minutes.
- **No guarantee of completeness.** If more than about 300 new listings appear
  in one category between two runs, some are missed.

## 6. Change settings

All settings are environment variables (see `config.py`). In GitHub, add them
under **Settings → Secrets and variables → Actions → Variables**:

| Variable | Default | Meaning |
|---|---|---|
| `CATEGORIES` | the three categories | `Name:id,Name:id` |
| `PAGE_SIZE` | 100 | products per request (max 200) |
| `MAX_PAGES` | 3 | pages per category per run |
| `MAX_ITEM_AGE_HOURS` | 48 | older listings are stored, not reported |

To change the speed, edit the cron line in `.github/workflows/tracker.yml`:

```yaml
on:
  schedule:
    - cron: "*/5 * * * *"   # every 5 minutes
```

`*/10` = every 10 minutes. `0 * * * *` = every hour.
GitHub does not run schedules faster than every 5 minutes.

## 7. If a message does not come

| Look at | What it tells you |
|---|---|
| Actions tab, red run | The job failed. Open the log. |
| Log line `Dolap refused access` | Dolap blocked the request. Do not loop; wait, then check `selftest.py`. |
| Log line `Missing settings` | A secret is missing or has a wrong name. |
| `state/state.json` → `pending` | Messages Telegram refused. They are retried each run. |
| `state/state.json` → `errors` | The last 20 errors. |
| `state/state.json` → `categories` | Last run time and result per category. |
| Telegram: bot does not answer | Press **Start** in the bot chat first. |

## 8. Run it on your own computer (for testing)

```bash
python -m venv .venv
.venv\Scripts\activate        # Windows
source .venv/bin/activate     # macOS / Linux
pip install -r requirements.txt
set TELEGRAM_BOT_TOKEN=...    # Windows; use export on macOS/Linux
set TELEGRAM_CHAT_ID=...
python selftest.py            # all checks
set DRY_RUN=1
python main.py                # prints messages, sends nothing
```

`DRY_RUN=1` is the safe way to look at the output first.

## 9. Possible next steps (not built)

Price filter, keyword filter, brand filter, price-change messages, "listing
removed" messages, more receivers, more categories. Each one fits in
`config.py` plus one small function.
