import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException

from api.app import ohlcv, open_database, ss_signals, symbols
from api.ss_signals import evaluate_ss_history


def state(day, side, signal_day=None):
    return {
        "scrape_date": day, "symbol": "TEST", "side": side,
        "signal_date": signal_day or day, "signal_price": 10.0,
        "stop_level": 9.0, "stop_direction": "up", "current_price": 10.0,
        "ss_return_raw": 0.0,
    }


def bar(day, open_price, high, low, close=10.0):
    return {"date": day, "open_adj": open_price, "high_adj": high, "low_adj": low, "close_adj": close}


class SsEvaluationTests(unittest.TestCase):
    def test_transitions_fills_holding_excursions_and_costs(self):
        payload = evaluate_ss_history("TEST", [
            state("2026-01-02", "Sell"),
            state("2026-01-03", "Sell"),
            state("2026-01-04", "Buy", "2026-01-01"),
            state("2026-01-07", "Sell", "2026-01-06"),
        ], [
            bar("2026-01-05", 100, 110, 95),
            bar("2026-01-06", 103, 120, 90),
            bar("2026-01-08", 110, 999, 1),
        ])
        self.assertEqual([event["event_type"] for event in payload["events"]], ["BUY", "SELL"])
        self.assertEqual(payload["events"][0]["marker_date"], "2026-01-04")
        self.assertEqual(payload["events"][0]["signal_date"], "2026-01-01")
        self.assertEqual(payload["events"][0]["execution_date"], "2026-01-05")
        self.assertEqual(payload["events"][0]["execution_price"], 100.0)
        self.assertEqual(payload["events"][1]["execution_date"], "2026-01-08")
        self.assertEqual(payload["events"][1]["execution_price"], 110.0)
        trade = payload["trades"][0]
        self.assertEqual(trade["status"], "COMPLETED")
        self.assertEqual(trade["holding_sessions"], 2)
        self.assertAlmostEqual(trade["gross_return_pct"], 10.0)
        self.assertAlmostEqual(trade["mfe_pct"], 20.0)
        self.assertAlmostEqual(trade["mae_pct"], -10.0)
        self.assertLess(trade["net_return_pct"], trade["gross_return_pct"])
        self.assertFalse(trade["slippage_included"])
        self.assertEqual(payload["cost_policy"]["capital_pkr"], 100000.0)

    def test_first_post_observation_missing_open_is_pending_without_fallback(self):
        payload = evaluate_ss_history("TEST", [
            state("2026-01-02", "Sell"), state("2026-01-03", "Buy"),
        ], [
            bar("2026-01-04", None, 12, 9, close=11),
            bar("2026-01-05", 11, 13, 10),
        ])
        event = payload["events"][0]
        self.assertEqual(event["execution_status"], "PENDING_DATA")
        self.assertEqual(event["execution_date"], "2026-01-04")
        self.assertIsNone(event["execution_price"])
        self.assertEqual(payload["trades"][0]["status"], "PENDING_DATA")

    def test_no_future_ohlc_is_pending_without_fabricated_fill(self):
        payload = evaluate_ss_history("TEST", [
            state("2026-01-02", "Sell"), state("2026-01-03", "Buy"),
        ], [bar("2026-01-03", 10, 11, 9)])
        event = payload["events"][0]
        trade = payload["trades"][0]
        self.assertEqual(event["execution_status"], "PENDING_DATA")
        self.assertIsNone(event["execution_date"])
        self.assertIsNone(event["execution_price"])
        self.assertEqual(trade["status"], "PENDING_DATA")
        self.assertIsNone(trade["gross_return_pct"])

    def test_open_trade_is_current_through_latest_session(self):
        payload = evaluate_ss_history("TEST", [
            state("2026-01-02", "Sell"), state("2026-01-03", "Buy"),
        ], [
            bar("2026-01-04", 100, 105, 98),
            bar("2026-01-05", 101, 115, 94),
        ])
        trade = payload["trades"][0]
        self.assertEqual(trade["status"], "OPEN")
        self.assertEqual(trade["holding_sessions"], 2)
        self.assertEqual(trade["excursion_status"], "UNREALIZED_CURRENT")
        self.assertAlmostEqual(trade["mfe_pct"], 15.0)
        self.assertAlmostEqual(trade["mae_pct"], -6.0)
        self.assertIsNone(trade["gross_return_pct"])


class ReadOnlyEndpointTests(unittest.TestCase):
    def setUp(self):
        handle = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        handle.close()
        self.path = Path(handle.name)
        connection = sqlite3.connect(self.path)
        connection.executescript("""
            CREATE TABLE ss_state (
              scrape_date TEXT, symbol TEXT, side TEXT, signal_date TEXT,
              signal_price REAL, stop_level REAL, stop_direction TEXT,
              current_price REAL, ss_return_raw REAL
            );
            CREATE TABLE daily_ohlc (
              symbol TEXT, trade_date TEXT, open_adj REAL, high_adj REAL,
              low_adj REAL, close_adj REAL, volume_adj REAL, volume INTEGER
            );
            INSERT INTO ss_state VALUES
              ('2026-01-02','TEST','Sell','2026-01-01',10,9,'down',10,0),
              ('2026-01-03','TEST','Buy','2026-01-02',10,9,'up',10,0);
            INSERT INTO daily_ohlc VALUES ('TEST','2026-01-04',10,11,9,10.5,1000,1000);
        """)
        connection.commit()
        connection.close()

    def tearDown(self):
        self.path.unlink(missing_ok=True)

    def test_endpoint_and_connection_are_read_only(self):
        with patch.dict(os.environ, {"PSX_DB_PATH": str(self.path)}):
            payload = ss_signals("test")
            self.assertEqual(payload["events"][0]["observed_date"], "2026-01-03")
            connection = open_database()
            with self.assertRaises(sqlite3.OperationalError):
                connection.execute("INSERT INTO daily_ohlc VALUES ('X','2026-01-01',1,1,1,1,1,1)")
            connection.close()

    def test_unknown_symbol_is_404(self):
        with patch.dict(os.environ, {"PSX_DB_PATH": str(self.path)}):
            with self.assertRaises(HTTPException) as caught:
                ss_signals("NONE")
            self.assertEqual(caught.exception.status_code, 404)

    def test_existing_symbol_and_ohlcv_contracts_are_unchanged(self):
        with patch.dict(os.environ, {"PSX_DB_PATH": str(self.path)}):
            self.assertEqual(symbols(), ["TEST"])
            self.assertEqual(ohlcv("test"), [{
                "date": "2026-01-04", "open": 10.0, "high": 11.0,
                "low": 9.0, "close": 10.5, "volume": 1000.0,
            }])


if __name__ == "__main__":
    unittest.main()
