"""Unit tests for Ticker Scout. No network: all paths use fixtures."""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ticker_scout as ts


def _abi_string(s):
    b = s.encode()
    return ("0x" + (32).to_bytes(32, "big").hex()
            + len(b).to_bytes(32, "big").hex()
            + b.hex() + "00" * ((32 - len(b) % 32) % 32))


class TestAbiDecoding(unittest.TestCase):
    def test_decode_string(self):
        self.assertEqual(ts.decode_abi_string(_abi_string("bCSPX")), "bCSPX")

    def test_decode_string_empty(self):
        self.assertIsNone(ts.decode_abi_string("0x"))

    def test_decode_uint(self):
        self.assertEqual(ts.decode_abi_uint("0x2a"), 42)

    def test_decode_uint_empty(self):
        self.assertIsNone(ts.decode_abi_uint("0x"))


class TestRegistry(unittest.TestCase):
    def test_all_addresses_wellformed(self):
        for ticker, entry in ts.REGISTRY.items():
            self.assertTrue(entry["address"].startswith("0x"),
                            ticker)
            self.assertEqual(len(entry["address"]), 42, ticker)
            self.assertIn(entry["chain"], ("base", "sepolia"))

    def test_registry_covers_demo_tickers(self):
        for t in ("TSLA", "CSPX", "COIN", "MSFT", "GOOGL"):
            self.assertIn(t, ts.REGISTRY)

    def test_sepolia_demo_is_labelled_not_a_stock(self):
        self.assertIn("not a stock", ts.SEPOLIA_DEMO["issuer"])
        self.assertEqual(len(ts.SEPOLIA_DEMO["address"]), 42)


class TestBrief(unittest.TestCase):
    def setUp(self):
        self.onchain = dict(ts.FIXTURES["TSLA"])
        self.headlines = [{"title": "Tesla stock closes at a 5-month high",
                           "source": "Yahoo Finance",
                           "pubDate": "Thu, 03 Dec 2026"}]

    def test_brief_contains_real_supply(self):
        md = ts.build_brief("TSLA", ts.REGISTRY["TSLA"], self.onchain,
                            self.headlines, "2026-12-03 15:30:00")
        self.assertIn("6,236.92447687", md)
        self.assertIn("TSLAc", md)
        self.assertIn("0xb2000000000000000000001e800a7f5189430cD0", md)
        self.assertIn("not financial advice", md)

    def test_brief_zero_supply_note(self):
        onchain = dict(self.onchain, total_supply=0)
        md = ts.build_brief("MSFT", ts.REGISTRY["MSFT"], onchain, [],
                            "2026-12-03 15:30:00")
        self.assertIn("total supply is zero", md)

    def test_brief_no_headlines_is_honest(self):
        md = ts.build_brief("TSLA", ts.REGISTRY["TSLA"], self.onchain, [],
                            "2026-12-03 15:30:00")
        self.assertIn("No headlines fetched", md)

    def test_text_version_strips_markdown(self):
        md = ts.build_brief("TSLA", ts.REGISTRY["TSLA"], self.onchain,
                            self.headlines, "2026-12-03 15:30:00")
        txt = ts.brief_markdown_to_text(md)
        self.assertNotIn("**", txt)
        self.assertNotIn("# ", txt)
        self.assertIn("6,236.92447687", txt)

    def test_sepolia_demo_brief_is_not_a_stock(self):
        onchain = {"chain": "sepolia",
                   "address": ts.SEPOLIA_DEMO["address"], "block": 66947574,
                   "rpc": "fixture", "name": "Wrapped Ether",
                   "symbol": "WETH", "decimals": 18,
                   "total_supply": 17064.433787480655,
                   "total_supply_raw": 17064433787480655}
        md = ts.build_brief("WETH", ts.SEPOLIA_DEMO, onchain, [],
                            "2026-12-03 15:30:00")
        self.assertIn("demo token, not a stock", md)
        self.assertIn("play money", md)
        self.assertNotIn("only as good as n/a", md)


class TestWatchlist(unittest.TestCase):
    def test_add_and_check_detects_supply_change(self):
        with tempfile.TemporaryDirectory() as d:
            ts.watch_add(d, "TSLA")
            data = ts.load_watchlist(d)
            self.assertEqual(data["tickers"][0]["ticker"], "TSLA")
            # First check records the fixture supply.
            alerts = ts.watch_check(d, fixture=True)
            self.assertTrue(any("first read" in a for a in alerts))
            # Second check with the same fixture: unchanged.
            alerts = ts.watch_check(d, fixture=True)
            self.assertTrue(any("unchanged" in a for a in alerts))
            # Tamper the stored supply: next check must flag the change.
            data = ts.load_watchlist(d)
            data["tickers"][0]["last_supply"] = 1.0
            ts.save_watchlist(d, data)
            alerts = ts.watch_check(d, fixture=True)
            self.assertTrue(any("supply changed" in a for a in alerts))

    def test_add_unknown_ticker_exits(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(SystemExit):
                ts.watch_add(d, "NOPE")


if __name__ == "__main__":
    unittest.main()
