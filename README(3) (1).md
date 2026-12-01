# XEN GRAM — Render deployment

This project runs as **one Render Web Service**. The Flask app serves the Telegram Mini App and API, while the Telegram bot runs in the same Python process. It is not a Static Site.

## Files in this project

- `bot.py` — starts the Telegram bot and Flask server
- `web.py` — Mini App interface and backend API (the page is embedded and served by Flask)
- `database.py` — SQLite database functions
- `requirements.txt` — Python dependencies
- `render.yaml` — Render service and persistent disk configuration
- `index.html` — supplied original interface file; the current Flask app serves its embedded interface from `web.py`

## Deploy on Render

1. Put all six files in the **root** of one GitHub repository. Keep the filenames exactly as shown.
2. Open Render and choose **New → Blueprint**.
3. Connect the GitHub repository containing these files.
4. Render reads `render.yaml` and creates the `xen-gram` Web Service. The Blueprint uses the Starter plan because it attaches a persistent disk at `/var/data`.
5. In the service's Environment settings, set:
   - `BOT_TOKEN` — the token from BotFather (keep it private)
   - `BOT_USERNAME` — the bot username without the `@`
   - `WEBAPP_URL` — the exact public HTTPS URL Render assigns to this service
6. Save the environment variables and deploy/redeploy.
7. Open the service URL and check that the XEN GRAM Mini App loads. Open `/health` to check that the web service responds.

The Blueprint preconfigures `ADMIN_IDS` and `OWNER_CHAT_ID` as `8243824380`, `PAYOUT_CHANNEL` as `@TGCRYPTOUPDATEZ`, and `DB_PATH` as `/var/data/xen_gram.db`. Do not change these unless you intend to change the admin, payout recipient, or storage location.

## Manual payout notifications

When a user submits a withdrawal, XEN GRAM records the request and attempts to send the same payout request to both destinations:

- **Owner private Telegram chat:** ID `8243824380` (the owner account shown as `@Kyrodev`). The owner must open the bot and press **Start** before Telegram will allow the bot to DM them.
- **Payout channel:** `@TGCRYPTOUPDATEZ`. Add the bot to that channel as an administrator with permission to post messages.

Each request includes the receipt/request ID, Telegram user ID, TON amount, and TON wallet address. **Payment is manual**; this setup does not automatically transfer TON.

The existing Mini App support contact is left unchanged. The bot's existing support button default is `https://t.me/TGCRYPTOUPDATEZZ`; it is separate from the payout channel, which is `@TGCRYPTOUPDATEZ` (single Z at the end).

## Important notes

- Keep `BOT_TOKEN` secret. Never put it in `index.html` or publish it in GitHub.
- Keep the persistent disk mounted at `/var/data`; the database path must remain `/var/data/xen_gram.db`.
- Do not run multiple service instances against this SQLite database.
- If Render assigns a URL different from `https://xen-gram.onrender.com`, update `WEBAPP_URL` to the exact assigned URL and redeploy.
- A successful deploy does not prove Telegram notifications are working. Test with a small withdrawal after the bot has been started by the owner and added as a channel admin.
