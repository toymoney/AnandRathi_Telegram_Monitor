# Anand Rathi → Telegram

**Current mode: silent recording.** Every pick is appended to `data/picks.csv` (symbol, BUY/SELL, category, reco price, target, stop loss, potential return, publish date, time recorded) and the full record to `data/picks_raw.jsonl`. No Telegram messages are sent. To resume alerts, add the repository variable `SEND_ALERTS` = `true` (Settings → Secrets and variables → Actions → Variables). Picks already on the site when logging started are logged once as `BACKFILL`. A failed check writes `last_error` into `data/state.json`.

**Outcome tracking.** About once an hour, `outcomes.py` checks every recorded stock/ETF call against Yahoo Finance prices after its publish time and rewrites `data/outcomes.csv` (TARGET_HIT, STOP_HIT, BOTH_SAME_BAR when both fall in one 15-minute bar, OPEN, NO_DATA) and `data/outcomes_summary.csv` (hit counts per category). Option calls are not tracked: the website gives no strike or expiry. Each check is limited to 2 minutes, and live runs save to the repo after every check.

1. Create a dedicated GitHub repository. Upload `monitor.py` to its root and create `.github/workflows/research.yml` using the included file. GitHub's upload screen may omit hidden folders: create the workflow by its full path if necessary.
2. Settings → Secrets and variables → Actions → New repository secret: add `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`. Start a chat with your bot first. Never put the token in source code.
3. Settings → Actions → General: allow Actions and read/write workflow permissions. The default branch must permit the bot to commit `data/state.json`.
4. Actions → Anand Rathi Telegram Monitor → Run workflow. Leave live_minutes=0 for the initial check. Today's available picks are sent; historical picks are recorded silently.
5. Automatic checks run every five minutes, all day, including weekends. Optional manual live_minutes=330 checks every 60 seconds for 5.5 hours. Scheduled runs serialize behind that live run. GitHub queue delays and handovers mean there is no instant-delivery guarantee.

Each alert contains symbol, direction, category, recommendation price, target, stop loss, potential return, source timestamp, detection time and source link. New IDs and changed recommendation fields trigger alerts. All publicly server-rendered category datasets are scanned, not just the nine cards in the All tab. No guessed names or prices, PDF extraction, account login, or private APIs. Blurred card text already delivered in public HTML is readable; the script does not change the website or unlock an account.

On a fresh installation only today's records are sent. Afterwards every newly observed ID is sent even if it has an older publication date, to catch delayed postings. State persists as a repository commit. Do not delete it unless you want to reset deduplication. A successful send followed by a runner crash or failed state push can cause duplicates; Telegram and GitHub do not offer an atomic exactly-once transaction. Failed sends stay pending. Parse failures fail the workflow rather than silently reporting zero picks. Five consecutive errors end a manual live run.

Coverage is limited to records the website returns. A pick posted and removed between checks can be missed. A category not embedded by the server is not covered; the parser fails if no supported records remain. Website caching may delay visibility. No bot delivery was tested without your credentials.

Public repositories expose research history in state (hashes and IDs only); never commit secrets. Private repositories consume your Actions allowance. Five-minute all-day checks can exceed a private repository's monthly allowance. GitHub may disable schedules on inactive public repositories after 60 days. See GitHub Actions schedule documentation.

Local diagnostics (no external dependencies):
```
python monitor.py --dry-run
python -m unittest discover -s tests
```

To pause, disable this workflow in Actions. Re-enable to resume.
