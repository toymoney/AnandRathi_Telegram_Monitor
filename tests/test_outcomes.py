import unittest
from datetime import datetime
import outcomes

IST = outcomes.IST


def bar(day, hm, high, low, close):
    h, m = map(int, hm.split(':'))
    return (datetime(2026, 12, day, h, m, tzinfo=IST), high, low, close)


class OutcomeTests(unittest.TestCase):
    pick = {'callType': 'BUY', 'recoPrice': '100', 'targetPrice': '105', 'stopLoss': '97',
            'date': '2026-12-28 10:30:00'}

    def test_target_first(self):
        bars = [bar(28, '10:15', 110, 90, 100),  # before publish: ignored
                bar(28, '10:30', 101, 99, 100), bar(29, '09:15', 105.5, 100, 105)]
        out = outcomes.evaluate(self.pick, bars, daily=False)
        self.assertEqual(out['status'], 'TARGET_HIT')
        self.assertEqual(out['hit_at_ist'], '2026-12-29 09:15')

    def test_stop_first_and_same_bar(self):
        out = outcomes.evaluate(self.pick, [bar(28, '11:00', 101, 96.5, 97)], daily=False)
        self.assertEqual(out['status'], 'STOP_HIT')
        out = outcomes.evaluate(self.pick, [bar(28, '11:00', 106, 96, 100)], daily=False)
        self.assertEqual(out['status'], 'BOTH_SAME_BAR')

    def test_open_and_sell(self):
        out = outcomes.evaluate(self.pick, [bar(28, '11:00', 102, 99, 101)], daily=False)
        self.assertEqual((out['status'], out['return_pct'], out['best_pct']), ('OPEN', 1.0, 2.0))
        sell = dict(self.pick, callType='SELL', targetPrice='95', stopLoss='103')
        out = outcomes.evaluate(sell, [bar(28, '11:00', 101, 94, 96)], daily=False)
        self.assertEqual(out['status'], 'TARGET_HIT')

    def test_daily_skips_publish_day(self):
        out = outcomes.evaluate(self.pick, [bar(28, '00:00', 120, 80, 100)], daily=True)
        self.assertEqual(out['status'], 'NO_BARS_YET')

    def test_options_not_tracked(self):
        self.assertFalse(outcomes.trackable({'callType': 'BUY', 'category': 'INDEX OPTION',
                                             'targetPrice': '135', 'recoPrice': '80'}))


if __name__ == '__main__':
    unittest.main()
