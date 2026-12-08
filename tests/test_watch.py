import unittest

from scanner.watch import brief_text, diff_snapshots


def snap(rows, generated="2026-12-08T00:00:00+00:00"):
    return {"generated_at": generated, "rows": rows}


BASE = [
    {"address": "A", "symbol": "aaa", "score": 50, "band": "thin", "liquidity_usd": 1000},
    {"address": "B", "symbol": "bbb", "score": 20, "band": "risky", "liquidity_usd": 2000},
]


class DiffTests(unittest.TestCase):
    def test_no_change_is_empty(self):
        self.assertEqual(diff_snapshots(snap(BASE), snap(BASE)), [])

    def test_band_change_is_reported(self):
        cur = [dict(BASE[0], band="solid"), BASE[1]]
        events = diff_snapshots(snap(BASE), snap(cur))
        kinds = {(e["kind"], e["symbol"]) for e in events}
        self.assertIn(("band", "aaa"), kinds)

    def test_score_threshold_is_respected(self):
        small = [dict(BASE[0], score=55), BASE[1]]
        self.assertEqual([e for e in diff_snapshots(snap(BASE), snap(small)) if e["kind"] == "score"], [])
        big = [dict(BASE[0], score=70), BASE[1]]
        self.assertEqual(len([e for e in diff_snapshots(snap(BASE), snap(big)) if e["kind"] == "score"]), 1)

    def test_liquidity_move_is_reported(self):
        cur = [BASE[0], dict(BASE[1], liquidity_usd=4000)]
        events = diff_snapshots(snap(BASE), snap(cur))
        liq = [e for e in events if e["kind"] == "liquidity"]
        self.assertEqual(len(liq), 1)
        self.assertEqual(liq[0]["symbol"], "bbb")

    def test_entered_and_dropped(self):
        cur = [BASE[0], {"address": "C", "symbol": "ccc", "score": 60, "band": "solid", "liquidity_usd": 9000}]
        kinds = {e["kind"] for e in diff_snapshots(snap(BASE), snap(cur))}
        self.assertIn("entered", kinds)
        self.assertIn("dropped", kinds)

    def test_brief_mentions_counts(self):
        cur = [dict(BASE[0], band="solid"), dict(BASE[1], score=40)]
        events = diff_snapshots(snap(BASE), snap(cur))
        text = brief_text(events, snap(cur))
        self.assertIn("2 tokens scanned", text)
        self.assertIn("2 notable change", text)

    def test_brief_without_events(self):
        text = brief_text([], snap(BASE))
        self.assertIn("no material change", text)


if __name__ == "__main__":
    unittest.main()
