"""Read publicly served research data; no login or restricted endpoint access."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from urllib.request import Request, urlopen
from urllib.error import HTTPError

URL = 'https://anandrathi.com/research'
STATE = Path('data/state.json')
PICKS_CSV = Path('data/picks.csv')
PICKS_RAW = Path('data/picks_raw.jsonl')
IST = ZoneInfo('Asia/Kolkata')
# Silent recording by default. Set repository variable SEND_ALERTS=true to resume Telegram alerts.
SEND_ALERTS = os.environ.get('SEND_ALERTS', 'false').strip().lower() == 'true'
CSV_FIELDS = ['recorded_ist', 'event', 'id', 'symbol', 'callType', 'category', 'recoPrice',
              'targetPrice', 'stopLoss', 'potentialReturn', 'date']


def parse(html):
    # Next.js streams JSON-encoded strings inside self.__next_f.push calls.
    chunks = []
    for match in re.finditer(r'self\.__next_f\.push\((.*?)\)</script>', html, re.S):
        try:
            value = json.loads(match.group(1))
            if len(value) > 1 and isinstance(value[1], str):
                chunks.append(value[1])
        except (ValueError, TypeError):
            continue
    stream = ''.join(chunks)
    found = {}
    decoder = json.JSONDecoder()
    # Parse complete objects, including nested objects, without guessing numeric values.
    for match in re.finditer(r'\{"id"\s*:', stream):
        try:
            row, _ = decoder.raw_decode(stream[match.start():])
        except ValueError:
            continue
        if all(k in row for k in ('id', 'symbol', 'callType', 'recoPrice', 'targetPrice', 'date')):
            found[str(row['id'])] = row
    if not found:
        raise RuntimeError('No research records parsed: website changed or request blocked. State retained.')
    return sorted(found.values(), key=lambda r: (r['date'], str(r['id'])))


def fetch():
    request = Request(URL, headers={'User-Agent': 'ResearchNotificationMonitor/1.0', 'Cache-Control': 'no-cache'})
    with urlopen(request, timeout=45) as response:
        return parse(response.read().decode('utf-8'))


def fingerprint(row):
    fields = {k: row.get(k) for k in ('symbol', 'callType', 'category', 'recoPrice', 'targetPrice', 'stopLoss', 'date')}
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()


def message(row, updated=False):
    now = datetime.now(IST).strftime('%d %b %Y %H:%M:%S IST')
    return (f"ANAND RATHI — {'UPDATED' if updated else 'NEW'} RESEARCH\n"
            f"{row['callType']} — {row['symbol']}\nCategory: {row.get('category', 'NA')}\n"
            f"Reco price: ₹{row['recoPrice']}\nTarget: ₹{row['targetPrice']}\n"
            f"Stop loss: {row.get('stopLoss') if row.get('stopLoss') is not None else 'NA'}\n"
            f"Potential return: {row.get('potentialReturn', 'NA')}%\n"
            f"Website date/time: {row['date']} (as published)\nDetected: {now}\n{URL}\n"
            'Source recommendation; not a live execution price.')


def send(text):
    token = os.environ.get('TELEGRAM_BOT_TOKEN', '')
    chat = os.environ.get('TELEGRAM_CHAT_ID', '')
    if not token or not chat:
        raise RuntimeError('Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID repository secrets.')
    payload = json.dumps({'chat_id': chat, 'text': text, 'disable_web_page_preview': True}).encode()
    request = Request(f'https://api.telegram.org/bot{token}/sendMessage', data=payload,
                      headers={'Content-Type': 'application/json'})
    try:
        with urlopen(request, timeout=30) as response:
            result = json.load(response)
    except HTTPError as error:
        # Never log request URLs: they contain the bot token.
        raise RuntimeError(f'Telegram HTTP status {error.code}; record remains pending.') from None
    except Exception:
        raise RuntimeError('Telegram request failed; record remains pending.') from None
    if not result.get('ok'):
        raise RuntimeError('Telegram did not confirm delivery.')


def logged_ids():
    if not PICKS_CSV.exists():
        return set()
    with PICKS_CSV.open(newline='', encoding='utf-8') as handle:
        return {row['id'] for row in csv.DictReader(handle)}


def record(row, event):
    """Append one pick to the CSV log and the full raw record to JSONL."""
    PICKS_CSV.parent.mkdir(exist_ok=True)
    now = datetime.now(IST).isoformat(timespec='seconds')
    new_file = not PICKS_CSV.exists()
    with PICKS_CSV.open('a', newline='', encoding='utf-8') as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
        if new_file:
            writer.writeheader()
        values = {k: row.get(k) for k in CSV_FIELDS if k not in ('recorded_ist', 'event')}
        writer.writerow({'recorded_ist': now, 'event': event, **values})
    with PICKS_RAW.open('a', encoding='utf-8') as handle:
        handle.write(json.dumps({'recorded_ist': now, 'event': event, 'row': row}, ensure_ascii=False) + '\n')


def save(state):
    STATE.parent.mkdir(exist_ok=True)
    temporary = STATE.with_suffix('.tmp')
    temporary.write_text(json.dumps(state, indent=2), encoding='utf-8')
    temporary.replace(STATE)


CHECK_LIMIT_SECONDS = 120
OUTCOME_EVERY_MINUTES = 60


class CheckTimeout(Exception):
    pass


def _on_alarm(signum, frame):
    raise CheckTimeout(f'check took longer than {CHECK_LIMIT_SECONDS}s')


def persist_to_repo():
    """Commit and push data/ after a check, so a long or stuck run never loses records."""
    if os.environ.get('GITHUB_ACTIONS') != 'true':
        return
    run = lambda *a: subprocess.run(list(a), capture_output=True, text=True, timeout=60)
    run('git', 'add', 'data')
    if run('git', 'diff', '--cached', '--quiet').returncode == 0:
        return
    identity = ['-c', 'user.name=github-actions[bot]',
                '-c', 'user.email=41898282+github-actions[bot]@users.noreply.github.com']
    if run('git', *identity, 'commit', '-m', 'Save research monitor state [skip ci]').returncode != 0:
        print('Warning: could not commit state this check.', flush=True)
        return
    branch = os.environ.get('GITHUB_REF_NAME', 'main')
    for _ in range(3):
        run('git', *identity, 'pull', '--rebase', '-X', 'theirs', 'origin', branch)
        if run('git', 'push', 'origin', f'HEAD:{branch}').returncode == 0:
            return
        time.sleep(5)
    print('Warning: could not push state this check; will retry after the next one.', flush=True)


def maybe_update_outcomes(state):
    last = state.get('outcomes_checked_ist')
    if last and datetime.now(IST) - datetime.fromisoformat(last) < timedelta(minutes=OUTCOME_EVERY_MINUTES):
        return
    try:
        import outcomes
        outcomes.run()
        state['outcomes_checked_ist'] = datetime.now(IST).isoformat(timespec='seconds')
        state.pop('outcomes_error', None)
    except Exception as exc:  # outcome tracking must never stop pick recording
        state['outcomes_error'] = f'{type(exc).__name__}: {exc}'[:300]
    save(state)


def cycle(dry_run=False):
    rows = fetch()
    if dry_run:
        print(json.dumps({'records': len(rows), 'sample': rows[-3:]}, indent=2))
        return
    state = json.loads(STATE.read_text()) if STATE.exists() else {'seen': {}, 'initialized': False}
    today = datetime.now(IST).strftime('%Y-%m-%d')
    already_logged = logged_ids()
    for row in rows:
        key, version = str(row['id']), fingerprint(row)
        previous = state['seen'].get(key)
        if previous == version:
            # Picks seen before logging existed get their details recorded once.
            if key not in already_logged:
                record(row, 'BACKFILL')
                already_logged.add(key)
            continue
        record(row, 'UPDATED' if previous is not None else 'NEW')
        already_logged.add(key)
        # First setup avoids sending historical category backlogs, but sends today's picks.
        if SEND_ALERTS and (state['initialized'] or row['date'].startswith(today)):
            send(message(row, updated=previous is not None))
            time.sleep(1)
        state['seen'][key] = version
        save(state)  # Persist each successful send; never mark failed deliveries as sent.
    state['initialized'] = True
    state['last_success_ist'] = datetime.now(IST).isoformat()
    state['records_in_response'] = len(rows)
    state['alerts_enabled'] = SEND_ALERTS
    state.pop('last_error', None)
    save(state)
    signal.alarm(0)  # the pick check is done; outcome download has its own timeouts
    maybe_update_outcomes(state)
    print(f"Successful check: {len(rows)} unique research records across server-rendered categories.")


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--dry-run', action='store_true')
    p.add_argument('--minutes', type=int, default=0)
    args = p.parse_args()
    deadline = time.monotonic() + args.minutes * 60
    failures = 0
    while True:
        signal.signal(signal.SIGALRM, _on_alarm)
        signal.alarm(CHECK_LIMIT_SECONDS)
        try:
            cycle(args.dry_run)
            failures = 0
        except Exception as exc:
            failures += 1
            print(f'Check failed ({failures}): {type(exc).__name__}: {exc}', flush=True)
            if not args.dry_run and STATE.exists():
                # Leave a trace in the repo so a stopped monitor is visible from its history.
                state = json.loads(STATE.read_text())
                state['last_error'] = {'at_ist': datetime.now(IST).isoformat(timespec='seconds'),
                                       'error': f'{type(exc).__name__}: {exc}'[:300]}
                save(state)
        finally:
            signal.alarm(0)
        if not args.dry_run and args.minutes > 0:
            persist_to_repo()
        if failures and (args.minutes == 0 or failures >= 5):
            raise SystemExit(1)
        if args.dry_run or time.monotonic() + 60 >= deadline:
            break
        time.sleep(60)
