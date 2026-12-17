# BEAX Chromium Monitor — v3

A single-file Telegram monitor for public Instagram profiles you own or are authorized to monitor. No Instagram session ID, private API, proxy rotation or login is required. Chromium reads public page metadata only. It cannot guarantee Instagram will expose any particular data or determine a definitive ban or verification status.

## Deploy on Render (Docker)

1. Extract the ZIP into a repository (the three required runtime files are `mahi.py`, `requirements.txt`, `Dockerfile`).
2. Create a Docker Web Service connected to the repository. The included Dockerfile handles the browser dependencies and start command.
3. Set `BOT_TOKEN` to your Telegram bot token (secret) and `OWNER_ID` to your numeric Telegram user ID. Optionally set `CHECK_INTERVAL_SECONDS` (minimum 1800) and `DB_PATH` (Docker defaults to `/app/data/monitor.sqlite3`).
4. Set `/health` as the health check path. Run one instance only. Ensure the bot token is not in use by an existing webhook or polling instance.

For persistence, attach a writable persistent disk at `/app/data` or adjust `DB_PATH`. Render's free service may sleep or lose local state during restart/redeploy. The Docker image uses a non-root user; the mounted directory must be writable by that user. Chromium resource usage varies.

## Telegram menus (V3)

Type `/start` to open the original BEAX dashboard, adapted from the interaction patterns in the supplied UI reference. It includes colored inline buttons for profile scan, four watches, all watches, watch management, settings and help. Text menus edit the same message wherever Telegram permits. Photos are separate messages with action buttons; navigating from a photo opens a fresh text dashboard. A bare username or Profile Scan returns an existing saved observation; it never silently starts a new watch or forces a request outside the schedule.

Tap a watch, then send the username. Under My Watches, choose a profile to toggle individual watches or remove the profile after confirmation. Turning off its last active watch removes the profile. Settings displays the current owner-only configuration. Billing, subscriptions, session imports, and payment systems from the UI reference are not included.

Optional environment configuration: `BUTTON_STYLES=0` disables styled buttons. Define optional numeric Telegram custom emoji IDs such as `EMOJI_BTN_SCAN`, `EMOJI_BTN_BANWATCH`, `EMOJI_BTN_UNBANWATCH`, `EMOJI_BTN_POSTWATCH`, `EMOJI_BTN_VERIFYWATCH`, `EMOJI_BTN_LIST`, `EMOJI_BTN_HOME`, `EMOJI_BTN_ADD`, `EMOJI_BTN_SETTINGS`, `EMOJI_BTN_HELP` to customize icons when the bot is eligible. If optional decoration is rejected, a standard inline keyboard is retried.

## Commands

- `/start` or `/help` — menu
- `/add username` — enable all four watches
- `/banwatch username` — alert when a previously visible URL becomes unavailable after two scheduled HTTP 404/410 observations
- `/unbanwatch username` — alert when public visibility returns
- `/postwatch username` — detect changes in the public post count and newly observed public profile-grid links, when exposed (including older posts newly pinned or made visible)
- `/verifywatch username` — detect change between a displayed verification badge and a complete public header where it is not shown; hidden headers are inconclusive
- `/list` — list profile observations
- `/check username` or `/scan username` — send a cached, rendered JPEG card with username, display name, profile picture, posts, followers, following, visible badge status, and timestamps
- `/remove username` — remove all watches for that account

Each watch command adds the corresponding watch without disabling others. `/add` enables all four. Existing databases migrate automatically. Alerts attach an image of the saved profile observation at the time of the event. Missing data is displayed as unavailable, rather than fabricated. If the latest check is inconclusive, previously observed profile data is dated distinctly on the card.

## Check policy

At most 10 profiles, per-profile interval at least 30 minutes, at least 60 seconds between public profile checks. The owner-only cached scan command does not trigger a new request. HTTP 429, denied access, redirects, and missing metadata are not interpreted as a ban. Backoff is applied. Profile photos are retrieved only from allowlisted public image CDN links presented in the matched page, with size and timeout limits. The card preview uses fictional demo data.

## Local setup

```
python -m pip install -r requirements.txt
python -m playwright install --with-deps chromium
python mahi.py --self-test
python mahi.py --preview sample.jpg
python mahi.py
```

Set environment variables before running the bot. Optional `CHROMIUM_EXECUTABLE` can point to an existing browser binary.

## Verification

Python compilation, embedded JavaScript syntax, 20 isolated tests (watch logic, unknown states, metadata parsing, migration, JPEG generation, multipart upload construction, health, persistence, owner checks, inline menu actions, same-message editing) passed. Actual browser navigation against Instagram, Telegram UI rendering, API delivery and Docker/Render build have not been verified because Chromium is unavailable in the testing environment. Public markup varies; counts, badge and photo may be unavailable even if the page is public. An unavailable public URL is not proof of a ban.
