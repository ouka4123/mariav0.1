# How to run the Telegram bot (quick notice)

This is the short "what to paste where" guide. For the full project docs see
`README.md`.

---

## 1. Keys to paste in `.env`

Open the `.env` file in this folder and fill these lines. Save the file after
each change, then restart the bot (`.env` is only read at startup).

```env
In your telegram search for @botFather then press start or type /start 
# From @BotFather -> /mybots -> your bot -> API Token   "" create a name and username for it ""
TELEGRAM_BOT_TOKEN=123456789:AAHxxxxxxxxxxxxxxxxxxxxxxxx

# Your own numeric Telegram id, from @userinfobot (comma-separate several)
TELEGRAM_OWNER_USER_IDS=123456789
# Optional: lock the bot to this private chat id
TELEGRAM_OWNER_CHAT_ID=

# From https://aistudio.google.com/apikey (optional but recommended)
GEMINI_API_KEY=
GEMINI_MODEL=gemini-3.5-flash
```

Rules for the values:

- No quotes, no spaces around the values.
- `TELEGRAM_BOT_TOKEN` must look like `digits:letters_and_numbers`.
- Configure at least one of `TELEGRAM_OWNER_USER_IDS` or
  `TELEGRAM_OWNER_CHAT_ID`. If neither is valid, all importer updates are
  rejected.
- Without `GEMINI_API_KEY` the bot still works with the offline Arabic/French
  parser; the AI just adds better photo reading.

The website does **not** need a tunnel for local use: it runs at
`http://127.0.0.1:8000`.

---

## 2. Start the bot

Double-click **`run_bot.bat`**. It checks the token, applies migrations, starts
the local website if needed, then keeps the bot running in the CMD window.

The CMD window shows:

- the bot username, owner ids, AI model and website;
- `queue N · to review N` every ~15 seconds;
- one line per post, e.g. `✓ supplier: 2 draft(s) — Gold Ring, Blue Bracelet`;
- an error line if a post could not be processed.

Stop it with `Ctrl+C`.

> The local poller removes any Telegram webhook when it starts (and again if one
> is re-registered). Telegram does not allow `getUpdates` while a webhook is
> active, so this is what stops the `Conflict: can't use getUpdates method while
> webhook is active` error after a webhook was set on PythonAnywhere.

---

## 3. Forward posts in the correct order

You can use either order, and you can send several posts one after another:

```
image(s) → text   image(s) → text   ...
text → image(s)   text → image(s)   ...
```
and for now its not  good optimized for multuple posts but it can read read price as description easy to modify and just click button to go back 
- Send all photos of one product first, then the caption/price text in one
  message (or the other way around). The bot merges them into one draft.
- Multiple posts in a row are fine. Each post becomes its own draft or set.
- A Telegram **album** (several photos selected together) is grouped as one post.

**Do not mix two different products or two different prices in one text.** If a
caption contains several products with different prices, the bot splits them
into separate drafts. If a later details message has a different price, it is
kept as a separate draft instead of being glued to the photo draft.

---

## 4. What the bot reads

From the photos and the text, it fills:

- **Price** — only when clearly written (`35 درهم`, `45 DH`, `120 MAD`).
- **Variations** — colours/designs of the same model (multi-colour posts produce
  colour swatches on the storefront).
- **Cover / main photo** — first usable photo, editable in the review dashboard.
- **Pieces** — `3 قطع`, `2p`, `2 pcs` means that many pieces; a set/ensemble is
  one product with several included pieces.
- **Material / finish / colour** — e.g. `acier inoxydable` = stainless steel.
- **Colour after `اللون`** — the Arabic word(s) after it are the colour.

Nothing is ever published automatically unless you enable **Auto-publish** in
the dashboard settings. By default every post waits for your review. Supplier
prices are never shown on the public storefront.

---

## 5. Review drafts

Open `http://127.0.0.1:8000/dashboard/imports/` (it opens automatically).

- The list shows only drafts you have not decided on yet.
- **Before publishing** lists every missing item at once; Publish stays blocked
  until they are fixed.
- **Approve & publish** publishes in one click; a separate Approve click is
  optional.
- Every draft has **Delete**.

---

## 6. Token-saving behaviour (on by default)

- Text-only captions that the offline parser already understood skip Gemini.
- Photos are sent at 768 px, near-identical copies are skipped.
- Identical caption + photos are cached for 24 hours.
- Text-only posts try the cheaper `gemini-3.5-flash-lite` first.

Change these in `.env` only if needed:

```env
IMPORT_AI_SKIP_TEXT=true
IMPORT_AI_CACHE_SECONDS=86400
GEMINI_TEXT_MODEL=gemini-3.5-flash-lite
```

---

## 7. If something looks wrong

1. Restart `run_bot.bat` after editing `.env` or the code.
2. Check the CMD window for the `✗` line and the reason.
3. In the dashboard, use **Re-run AI extraction** or **Parse caption text**.
4. A mixed draft can be **Delete**d and the post forwarded again in the correct
   order.
