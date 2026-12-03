import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import monitor

class MonitorTests(unittest.TestCase):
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
            with patch.object(monitor, 'STATE', path), patch.object(monitor, 'fetch', return_value=[self.row()]), patch.object(monitor.time, 'sleep'):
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

if __name__ == '__main__':
    unittest.main()
