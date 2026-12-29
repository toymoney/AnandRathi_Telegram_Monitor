import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import monitor

class MonitorTests(unittest.TestCase):
    def setUp(self):
        stub = patch.object(monitor, 'maybe_update_outcomes')  # no price downloads in tests
        stub.start()
        self.addCleanup(stub.stop)

    def row(self):
        return dict(id=1, symbol='TEST', callType='BUY', recoPrice=100, targetPrice=110,
                    stopLoss=95, date='2026-12-01 10:00:00')

    def test_stream_and_dedup(self):
        row = self.row()
        text = json.dumps({'initialData': {'all': {'data': [row]}, 'category': {'data': [row]}}})
        html = '<script>self.__next_f.push(' + json.dumps([1, text]) + ')</script>'
        self.assertEqual(monitor.parse(html), [row])

    def test_blocked_response_fails(self):
        with self.assertRaises(RuntimeError):
            monitor.parse('<html>Access denied</html>')

    def test_send_failure_keeps_pending_and_success_deduplicates(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'state.json'
            path.write_text(json.dumps({'seen': {}, 'initialized': True}))
            with patch.object(monitor, 'STATE', path), patch.object(monitor, 'PICKS_CSV', Path(directory) / 'p.csv'), \
                    patch.object(monitor, 'PICKS_RAW', Path(directory) / 'p.jsonl'), patch.object(monitor, 'SEND_ALERTS', True), \
                    patch.object(monitor, 'fetch', return_value=[self.row()]), patch.object(monitor.time, 'sleep'):
                with patch.object(monitor, 'send', side_effect=RuntimeError('failed')):
                    with self.assertRaises(RuntimeError):
                        monitor.cycle()
                self.assertEqual(json.loads(path.read_text())['seen'], {})
                with patch.object(monitor, 'send') as send:
                    monitor.cycle()
                    monitor.cycle()
                    self.assertEqual(send.call_count, 1)
                    changed = self.row()
                    changed['targetPrice'] = 115
                    with patch.object(monitor, 'fetch', return_value=[changed]):
                        monitor.cycle()
                    self.assertEqual(send.call_count, 2)

    def test_silent_mode_records_without_sending(self):
        with tempfile.TemporaryDirectory() as directory:
            d = Path(directory)
            state = d / 'state.json'
            state.write_text(json.dumps({'seen': {'1': monitor.fingerprint(self.row())}, 'initialized': True}))
            fresh = dict(self.row(), id=2, symbol='NEWCO')
            with patch.object(monitor, 'STATE', state), patch.object(monitor, 'PICKS_CSV', d / 'p.csv'), \
                    patch.object(monitor, 'PICKS_RAW', d / 'p.jsonl'), patch.object(monitor, 'SEND_ALERTS', False), \
                    patch.object(monitor, 'fetch', return_value=[self.row(), fresh]), patch.object(monitor, 'send') as send:
                monitor.cycle()
                monitor.cycle()
                send.assert_not_called()
                lines = (d / 'p.csv').read_text().splitlines()
                self.assertEqual(len(lines), 3)  # header + backfill of id 1 + new id 2, no duplicates
                self.assertIn('BACKFILL', lines[1])
                self.assertIn('NEW', lines[2])
                self.assertIn('NEWCO', lines[2])
                self.assertEqual(len((d / 'p.jsonl').read_text().splitlines()), 2)


if __name__ == '__main__':
    unittest.main()
