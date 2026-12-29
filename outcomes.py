"""Track whether each recorded stock pick hit its target or stop loss first.

Reads data/picks.csv, downloads prices from Yahoo Finance's public chart endpoint
(NSE symbols as SYMBOL.NS) and rewrites data/outcomes.csv and data/outcomes_summary.csv.

Rules
- Only stock/ETF calls with a numeric target are tracked. Option calls are skipped:
  the website gives no strike or expiry, so the contract cannot be identified.
- Only price action AFTER the publish time counts. Picks up to 55 days old use
  15-minute bars; older picks use daily bars from the next session onwards.
- If target and stop fall inside the same bar, the order is unknown: BOTH_SAME_BAR.
- The reco price is assumed to be the entry; the script does not check that it was available.
"""
import csv
import json
import time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

IST = ZoneInfo('Asia/Kolkata')
PICKS_CSV = Path('data/picks.csv')
OUTCOMES_CSV = Path('data/outcomes.csv')
SUMMARY_CSV = Path('data/outcomes_summary.csv')
INTRADAY_DAYS = 55
FIELDS = ['id', 'symbol', 'category', 'callType', 'published_ist', 'reco', 'target', 'stop',
          'status', 'hit_at_ist', 'days_to_hit', 'last_price', 'return_pct', 'best_pct',
          'worst_pct', 'bars', 'checked_ist']


def num(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def latest_picks():
    """One row per pick id: the most recent version recorded."""
    if not PICKS_CSV.exists():
        return []
    picks = {}
    with PICKS_CSV.open(newline='', encoding='utf-8') as handle:
        for row in csv.DictReader(handle):
            picks[row['id']] = row
    return list(picks.values())


def trackable(row):
    category = (row.get('category') or '').upper()
    return (row.get('callType') in ('BUY', 'SELL') and 'OPTION' not in category
            and num(row.get('targetPrice')) is not None and num(row.get('recoPrice')) is not None)


def fetch_bars(symbol, interval, days):
    url = (f'https://query1.finance.yahoo.com/v8/finance/chart/{quote(symbol)}.NS'
           f'?interval={interval}&range={days}d&includePrePost=false')
    request = Request(url, headers={'User-Agent': 'Mozilla/5.0 (research-outcome-tracker)'})
    with urlopen(request, timeout=30) as response:
        result = json.load(response)['chart']['result'][0]
    quotes = result['indicators']['quote'][0]
    bars = []
    for i, stamp in enumerate(result.get('timestamp') or []):
        high, low, close = quotes['high'][i], quotes['low'][i], quotes['close'][i]
        if None in (high, low, close):
            continue
        bars.append((datetime.fromtimestamp(stamp, IST), high, low, close))
    return bars


def evaluate(row, bars, daily):
    side = row['callType']
    reco, target, stop = num(row['recoPrice']), num(row['targetPrice']), num(row.get('stopLoss'))
    published = datetime.fromisoformat(row['date']).replace(tzinfo=IST)
    if daily:  # a daily bar on the publish day includes prices from before the call
        after = [b for b in bars if b[0].date() > published.date()]
    else:
        after = [b for b in bars if b[0] >= published]
    out = {'status': 'OPEN', 'hit_at_ist': '', 'days_to_hit': '', 'bars': len(after)}
    if not after:
        out.update(status='NO_BARS_YET')
        return out
    best = worst = 0.0
    sign = 1 if side == 'BUY' else -1
    for stamp, high, low, close in after:
        fav = (high if side == 'BUY' else low)
        adv = (low if side == 'BUY' else high)
        best = max(best, sign * (fav - reco) / reco * 100)
        worst = min(worst, sign * (adv - reco) / reco * 100)
        hit_t = fav >= target if side == 'BUY' else fav <= target
        hit_s = stop is not None and (adv <= stop if side == 'BUY' else adv >= stop)
        if hit_t or hit_s:
            status = 'BOTH_SAME_BAR' if (hit_t and hit_s) else ('TARGET_HIT' if hit_t else 'STOP_HIT')
            out.update(status=status, hit_at_ist=stamp.strftime('%Y-%m-%d %H:%M'),
                       days_to_hit=round((stamp - published).total_seconds() / 86400, 1))
            break
    last = after[-1][3]
    out.update(last_price=round(last, 2), return_pct=round(sign * (last - reco) / reco * 100, 2),
               best_pct=round(best, 2), worst_pct=round(worst, 2))
    return out


def run():
    now = datetime.now(IST)
    rows, cache = [], {}
    for pick in latest_picks():
        if not trackable(pick):
            continue
        published = datetime.fromisoformat(pick['date']).replace(tzinfo=IST)
        daily = (now - published).days > INTRADAY_DAYS
        key = (pick['symbol'], daily)
        base = {'id': pick['id'], 'symbol': pick['symbol'], 'category': pick['category'],
                'callType': pick['callType'], 'published_ist': pick['date'], 'reco': pick['recoPrice'],
                'target': pick['targetPrice'], 'stop': pick.get('stopLoss') or '',
                'checked_ist': now.isoformat(timespec='seconds')}
        try:
            if key not in cache:
                cache[key] = fetch_bars(pick['symbol'], '1d' if daily else '15m', 400 if daily else 59)
                time.sleep(0.5)
            base.update(evaluate(pick, cache[key], daily))
        except Exception as exc:  # one bad symbol must not stop the rest
            base.update(status='NO_DATA', hit_at_ist=f'{type(exc).__name__}'[:60])
        rows.append(base)
    rows.sort(key=lambda r: r['published_ist'], reverse=True)
    with OUTCOMES_CSV.open('w', newline='', encoding='utf-8') as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    summary = {}
    for r in rows:
        s = summary.setdefault(r['category'], {'category': r['category'], 'calls': 0, 'TARGET_HIT': 0,
                                               'STOP_HIT': 0, 'BOTH_SAME_BAR': 0, 'OPEN': 0, 'other': 0})
        s['calls'] += 1
        s[r['status'] if r['status'] in s else 'other'] += 1
    with SUMMARY_CSV.open('w', newline='', encoding='utf-8') as handle:
        fields = ['category', 'calls', 'TARGET_HIT', 'STOP_HIT', 'BOTH_SAME_BAR', 'OPEN', 'other',
                  'target_hit_rate_of_closed_pct']
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for s in sorted(summary.values(), key=lambda s: -s['calls']):
            closed = s['TARGET_HIT'] + s['STOP_HIT']
            s['target_hit_rate_of_closed_pct'] = round(s['TARGET_HIT'] / closed * 100, 1) if closed else ''
            writer.writerow(s)
    print(f'Outcomes updated for {len(rows)} tracked picks.')
    return len(rows)


if __name__ == '__main__':
    run()
