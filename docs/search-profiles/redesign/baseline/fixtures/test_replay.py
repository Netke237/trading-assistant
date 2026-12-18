"""Known-answer checks for the P00.3 synthetic replay."""
from decimal import Decimal
import socket
import sqlite3
import unittest

from replay import isolate_process, load_fixtures, run


def setUpModule():
    scratch = isolate_process()
    unittest.addModuleCleanup(scratch.cleanup)


class ReplayTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixtures = load_fixtures()
        cls.output = run(cls.fixtures)

    def test_ups_historical_arithmetic(self):
        record = self.fixtures["historical_ups_record"]
        # The acceptance ledger gives all five source terms independently.
        points = sum(Decimal(str(rule["score"])) * Decimal(rule["weight"])
                     for rule in record["components"])
        self.assertEqual(points, Decimal("71.6"))
        self.assertEqual(round(points), 72)
        self.assertIsNone(record["expiry"])
        self.assertIsNone(record["contract_id"])

    def test_ups_synthetic_classic_precision_and_display_score(self):
        score = self.output["ups_synthetic"]["score"]
        self.assertEqual(score["evaluated_at"], "2030-10-15T21:00:00+00:00")
        self.assertEqual(score["horizon"], "Position")
        self.assertEqual(score["components"]["event"]["detail"]["days_to_event"], 128)
        self.assertEqual(
            {key: value["raw_score"] for key, value in score["components"].items()},
            {"trend": 100, "pullback": 63, "trigger": 10, "event": 90, "vol": 90},
        )
        self.assertEqual(score["unrounded_score"], 71.6)
        self.assertEqual(score["score"], 72)
        self.assertEqual(score["status"], "PASS")

    def test_saved_report_preserves_the_synthetic_contract_and_score(self):
        report = self.output["ups_synthetic"]["saved_report"]
        self.assertEqual(report["started_at"], "2030-10-15T21:00:00+00:00")
        self.assertEqual(report["result"]["timestamp"], report["started_at"])
        self.assertEqual(report["inputs"]["horizon_preset"], "SemiAnnual")
        self.assertEqual(report["inputs"]["hold_max_days"], 105)
        candidate, = report["result"]["candidates"]
        self.assertEqual(candidate["contract"], "UPS|115.5|2031-04-25|C")
        details = candidate["contractDetails"]
        self.assertEqual((details["strike"], details["right"], details["expiry"],
                          details["dte"], details["mid"]),
                         (115.5, "C", "2031-04-25", 192, 7.25))
        self.assertEqual(candidate["stockScore"], 72)
        self.assertEqual(candidate["stockExplanation"]["unrounded_score"], 71.6)
        self.assertTrue(candidate["stockExplanation"]["evaluated_at_unavailable"])

    def test_mirrored_bearish_and_contrary_direction(self):
        aligned = self.output["bearish_mirror"]
        contrary = self.output["contrary_bullish_on_bearish_bars"]
        self.assertEqual(aligned["direction"], "Bearish")
        self.assertEqual(aligned["unrounded_score"], 71.6)
        self.assertEqual(aligned["components"]["pullback"]["detail"]["retracement_pct"], 25.2)
        trend = contrary["components"]["trend"]
        self.assertEqual(trend["detail"]["adx_val"], 77.2)
        self.assertEqual(trend["detail"]["price_pts"], 0)
        self.assertEqual(trend["detail"]["slope_pts"], 0)
        self.assertEqual((trend["raw_score"], trend["status"]), (30, "REJECT"))
        self.assertEqual((contrary["score"], contrary["status"]), (45, "CAUTION"))

    def test_short_history_and_absent_iv_or_earnings_remain_visible(self):
        score = self.output["missing"]
        self.assertEqual((score["score"], score["status"]), (27, "REJECT"))
        self.assertFalse(score["components"]["trend"]["measured"])
        self.assertEqual(score["components"]["trend"]["detail"]["reason"], "insufficient_data")
        self.assertIsNone(score["components"]["event"]["detail"]["earnings_days"])
        self.assertTrue(score["components"]["event"]["detail"]["earnings_unknown"])
        vol = score["components"]["vol"]
        self.assertEqual(vol["detail"]["reason"], "no_iv_data")
        self.assertNotIn("iv_rank", vol["detail"])

    def test_bear_put_leg_identity_and_per_share_economics(self):
        spread = self.output["bear_put"]
        self.assertEqual(spread["spread_type"], "bear_put")
        self.assertEqual(
            [(leg["action"], leg["qty"], leg["strike"], leg["right"], leg["expiry"])
             for leg in spread["legs"]],
            [("BUY", 1, 120, "P", "2031-04-25"), ("SELL", 1, 110, "P", "2031-04-25")],
        )
        # Pay 5.75 and receive 2.50. The 10.00 width bounds payoff at 6.75.
        self.assertEqual(spread["net_debit_credit"], 3.25)
        self.assertEqual(spread["max_loss"], 3.25)
        self.assertEqual(spread["max_profit"], 6.75)
        self.assertEqual(spread["breakeven"], 116.75)

    def test_replay_process_rejects_network_and_disk_database_access(self):
        with self.assertRaisesRegex(PermissionError, "External socket"):
            socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        with self.assertRaisesRegex(PermissionError, "Only in-memory SQLite"):
            sqlite3.connect("forbidden-test.db")


if __name__ == "__main__":
    unittest.main()
