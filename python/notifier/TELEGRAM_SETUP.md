# Telegram notifications

This transport is optional. If you leave the variables unset, LazyLingo behaves as before and nothing is sent to Telegram.

You need two values:

- **`TELEGRAM_BOT_TOKEN`** — bot token from BotFather  
- **`TELEGRAM_CHAT_ID`** — where messages go: your private chat with the bot, or a group

Both are set in **`python/.env`** alongside your other settings.

---

## 1. Create a bot and get the token

1. Open [@BotFather](https://t.me/BotFather) in Telegram.
2. Send `/newbot`, choose a display name and a username (must end with `bot`).
3. BotFather replies with an **HTTP API token** — that is **`TELEGRAM_BOT_TOKEN`**.  
   It looks like `123456789:AA...`. Treat it as a secret; do not commit it to git.

Optionally turn off privacy mode for commands (`/setprivacy` → Disable) if you later want the bot to read commands in groups — not required for DM-only notifications.

---

## 2. Find `TELEGRAM_CHAT_ID`

A bot cannot message a user first until the user taps **Start** in the bot chat.

### Private chat

1. Open your bot by username and tap **Start** (or send any message).
2. In a browser, open (substitute your real token):

   `https://api.telegram.org/bot<TELEGRAM_BOT_TOKEN>/getUpdates`

3. In the JSON, find `"chat":{"id": ... }` for your conversation — that number is **`TELEGRAM_CHAT_ID`** (DMs are usually a positive id).

If `getUpdates` is empty, send another message to the bot in Telegram and refresh the URL.

### Group or supergroup

1. Add the bot to the group (grant permission to post if required).
2. Send something in the group (you can mention the bot).
3. Open the same `getUpdates` URL and find `chat.id` for that group — group ids are often **negative** (e.g. `-1001234567890`).

Copy the id **exactly**, as a number or string — quotes in `.env` are optional; avoid spaces.

---

## 3. Configure `.env`

In **`python/.env`**, add or fill in (see `.env.example`):

```env
TELEGRAM_BOT_TOKEN=123456789:AA_heNeTvOi_sekret
TELEGRAM_CHAT_ID=123456789
```

Restart the agent after changing env vars — new values apply on the next import of the `notifier` package.

---

## 4. Troubleshooting

| What you see | What to check |
|--------------|----------------|
| Console: `[notifier] Telegram HTTP 401` | Invalid or revoked bot token |
| `400 Bad Request` mentioning `chat not found` | Wrong `TELEGRAM_CHAT_ID`, or the user has not pressed Start for the bot |
| `403 Forbidden` / bot was blocked | User blocked the bot — unblock or use another chat |
| No console errors and nothing in Telegram | Empty token or chat id in `.env`; LazyLingo skips the transport |

To verify without running the full agent flow, see **`TELEGRAM_LOCAL_TEST.md`** in this folder.
