#!/usr/bin/env python3
"""Ticker Scout — a research agent for tokenized stocks on Base.

Given a ticker, it pulls READ-ONLY onchain data from a public Base RPC
endpoint (no API key, no wallet, no funding, no transactions) plus public
news headlines (Google News RSS, no key), and writes a plain-English
research brief. It never trades, never launches a token, and never gives
financial advice.

Chains:
  base    — Base mainnet (chain 8453). The registry below holds real
            tokenized-stock contracts verified live on Dec 3, 2026.
  sepolia — Base Sepolia testnet (chain 84532). No verified tokenized-stock
            contract exists there as of Dec 3, 2026, so the testnet demo
            reads WETH (a real Sepolia token) and says so plainly.

Usage:
  python3 ticker_scout.py list
  python3 ticker_scout.py brief TSLA [--chain base|sepolia] [--out DIR] [--data-dir DIR]
  python3 ticker_scout.py news TSLA
  python3 ticker_scout.py watch add TSLA
  python3 ticker_scout.py watch check [--chain base]
  python3 ticker_scout.py brief TSLA --fixture   # offline, bundled fixture data

Every number in a brief comes from a live RPC response (or a labelled
fixture) and is stamped with chain, block number, and UTC time.
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

VERSION = "0.1.0"

# Public RPC endpoints. No key, no account. First that answers wins.
RPCS = {
    "base": ["https://mainnet.base.org",
             "https://base-rpc.publicnode.com"],
    "sepolia": ["https://base-sepolia-rpc.publicnode.com",
                "https://sepolia.base.org"],
}
CHAIN_IDS = {"base": 8453, "sepolia": 84532}

# Registry of tokenized stocks on Base mainnet. Every address below was
# verified live on Dec 3, 2026: eth_getCode returned contract bytecode and
# eth_call name()/symbol()/decimals()/totalSupply() answered.
# Sources: docs.eco.com Base stock-token list; stocksonchain.io.
REGISTRY = {
    "TSLA": {"token": "TSLAc", "company": "Tesla Inc.", "issuer": "Coinbase",
             "chain": "base",
             "address": "0xb2000000000000000000001e800a7f5189430cD0"},
    "CSPX": {"token": "bCSPX", "company": "iShares Core S&P 500 UCITS ETF",
             "issuer": "Backed", "chain": "base",
             "address": "0xC3cE78B037DDA1B966D31EC7979d3f3a38571A8E"},
    "COIN": {"token": "bCOIN", "company": "Coinbase Global Inc.",
             "issuer": "Backed", "chain": "base",
             "address": "0xbbcb0356bB9e6B3Faa5CbF9E5F36185d53403Ac9"},
    "MSFT": {"token": "bMSFT", "company": "Microsoft Corp",
             "issuer": "Backed", "chain": "base",
             "address": "0x374A457967Ba24FD3Ae66294cAb08244185574b0"},
    "GOOGL": {"token": "bGOOGL", "company": "Alphabet Inc.",
              "issuer": "Backed", "chain": "base",
              "address": "0xEbee37Aaf2905b7BdA7E3b928043862e982E8F32"},
}

# Base Sepolia testnet demo token. Verified live Dec 3, 2026 (name
# "Wrapped Ether", symbol WETH, 18 decimals). This is NOT a tokenized
# stock — it stands in on testnet because no tokenized-stock contract
# could be verified on Base Sepolia. The brief says so.
SEPOLIA_DEMO = {"token": "WETH", "company": "Wrapped Ether (testnet demo token)",
                "issuer": "n/a — demo token, not a stock",
                "chain": "sepolia",
                "address": "0x4200000000000000000000000000000000000006"}

# ERC-20 read-only selectors.
SEL_NAME = "0x06fdde03"
SEL_SYMBOL = "0x95d89b41"
SEL_DECIMALS = "0x313ce567"
SEL_SUPPLY = "0x18160ddd"

NEWS_RSS = ("https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en")

DISCLAIMER = ("This brief is research, not financial advice. A tokenized stock "
              "is not the share itself: it tracks the share price through an "
              "issuer's certificate or debt note, carries issuer and custody "
              "risk, and may not be available to U.S. users. Ticker Scout "
              "never trades, never holds funds, and never launches tokens.")


# ---------------------------------------------------------------- RPC

def _post_json(url, payload, timeout=25):
    body = json.dumps(payload).encode()
    req = urllib.request.Request(
        url, data=body,
        headers={"Content-Type": "application/json", "User-Agent": "curl/8.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.load(resp)


def rpc_call(url, method, params, tries=4):
    """One JSON-RPC call with retries. Raises the last error."""
    payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    last = None
    for i in range(tries):
        try:
            out = _post_json(url, payload)
            if "error" in out:
                raise RuntimeError("RPC error: %s" % out["error"])
            return out["result"]
        except Exception as exc:  # noqa: BLE001 - retry, then surface
            last = exc
            time.sleep(1.5 * (i + 1))
    raise last


def rpc_first(chain, method, params):
    """Try each public endpoint for the chain until one answers."""
    errors = []
    for url in RPCS[chain]:
        try:
            return url, rpc_call(url, method, params)
        except Exception as exc:  # noqa: BLE001
            errors.append("%s: %s" % (url, exc))
    raise RuntimeError("all %s RPC endpoints failed: %s"
                       % (chain, " | ".join(errors)))


def decode_abi_string(hexdata):
    """Decode an ABI-encoded string return value."""
    if not hexdata or hexdata == "0x":
        return None
    raw = bytes.fromhex(hexdata[2:])
    if len(raw) < 64:
        return None
    length = int.from_bytes(raw[32:64], "big")
    return raw[64:64 + length].decode("utf-8", errors="replace")


def decode_abi_uint(hexdata):
    if not hexdata or hexdata == "0x":
        return None
    return int(hexdata, 16)


def read_token(chain, address):
    """Read name/symbol/decimals/totalSupply + block number, read-only."""
    rpc_url, block_hex = rpc_first(chain, "eth_blockNumber", [])
    block = int(block_hex, 16)
    _, code = rpc_first(chain, "eth_getCode", [address, "latest"])
    if code in ("0x", "0x0", None):
        raise RuntimeError("no contract code at %s on %s" % (address, chain))
    def _call(selector):
        _, result = rpc_first(
            chain, "eth_call", [{"to": address, "data": selector}, "latest"])
        return result
    name = decode_abi_string(_call(SEL_NAME))
    symbol = decode_abi_string(_call(SEL_SYMBOL))
    decimals = decode_abi_uint(_call(SEL_DECIMALS))
    supply_raw = decode_abi_uint(_call(SEL_SUPPLY))
    supply = None if supply_raw is None or decimals is None \
        else supply_raw / (10 ** decimals)
    return {"chain": chain, "address": address, "block": block,
            "rpc": rpc_url, "name": name, "symbol": symbol,
            "decimals": decimals, "total_supply": supply,
            "total_supply_raw": supply_raw}


# ---------------------------------------------------------------- news

def fetch_news(query, limit=3, timeout=25):
    """Top headlines from Google News RSS (no key). Returns [] on failure."""
    url = NEWS_RSS.format(q=urllib.request.quote(query + " stock"))
    req = urllib.request.Request(url, headers={"User-Agent": "curl/8.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = resp.read()
    except Exception:  # noqa: BLE001 - news is best-effort, never fatal
        return []
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        return []
    items = []
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        source = (item.findtext("source") or "").strip()
        pub = (item.findtext("pubDate") or "").strip()
        if title:
            items.append({"title": title, "source": source, "pubDate": pub})
        if len(items) >= limit:
            break
    return items


# ---------------------------------------------------------------- brief

FIXTURES = {
    "TSLA": {"chain": "base", "address": REGISTRY["TSLA"]["address"],
             "block": 67123456, "rpc": "fixture (offline)",
             "name": "Tesla Inc.", "symbol": "TSLAc", "decimals": 8,
             "total_supply": 6236.92447687,
             "total_supply_raw": 623692447687},
}


def build_brief(ticker, entry, onchain, headlines, as_of):
    """Render the plain-English brief (markdown). Pure function: testable."""
    lines = []
    lines.append("# Ticker Scout brief: %s" % ticker)
    lines.append("")
    lines.append("**Underlying:** %s" % entry["company"])
    lines.append("**Token:** %s (%s), issued by %s"
                 % (onchain.get("name") or entry["token"],
                    onchain.get("symbol") or entry["token"],
                    entry["issuer"]))
    lines.append("**Chain:** %s (chain id %s) — read-only, no wallet, no trade"
                 % (onchain["chain"], CHAIN_IDS[onchain["chain"]]))
    lines.append("**Contract:** `%s`" % onchain["address"])
    lines.append("**Data as of:** %s UTC, block %s (via %s)"
                 % (as_of, onchain["block"], onchain["rpc"]))
    lines.append("")
    lines.append("## What the token tracks")
    lines.append("")
    if onchain["chain"] == "sepolia":
        lines.append("WETH is wrapped ether: 1 WETH = 1 ETH, held on Base "
                     "Sepolia testnet. It is a demo token, not a stock and "
                     "not price exposure to any share — it is here only "
                     "because no tokenized-stock contract could be verified "
                     "on Base Sepolia.")
    else:
        lines.append("This token tracks the price of %s. It is a tokenized "
                     "stock: the token is not the share. Holders get price "
                     "exposure through the issuer's instrument, not a direct "
                     "shareholding or a vote." % entry["company"])
    lines.append("")
    lines.append("## Onchain snapshot")
    lines.append("")
    if onchain.get("total_supply") is None:
        lines.append("- Total supply: unreadable from the RPC response "
                     "(the contract answered, but the supply call did not).")
    else:
        lines.append("- Total supply: %s %s"
                     % (format(onchain["total_supply"], ","),
                        onchain.get("symbol") or entry["token"]))
    lines.append("- Decimals: %s" % onchain.get("decimals"))
    lines.append("- Contract code: present onchain (verified by eth_getCode).")
    if onchain.get("total_supply") == 0:
        lines.append("- Note: total supply is zero — no tokens are minted "
                     "right now. The contract exists, but there is nothing "
                     "in circulation to watch yet.")
    lines.append("")
    lines.append("## Recent headlines")
    lines.append("")
    if headlines:
        for h in headlines:
            lines.append("- %s (%s, %s)"
                         % (h["title"], h.get("source") or "Google News",
                            h.get("pubDate") or "undated"))
    else:
        lines.append("- No headlines fetched (news source unreachable at "
                     "brief time). The onchain numbers above are unaffected.")
    lines.append("")
    lines.append("## Risks to keep in mind")
    lines.append("")
    if onchain["chain"] != "sepolia":
        lines.append("- Issuer risk: the token is only as good as %s and its "
                     "custodian. Read the issuer's own prospectus before "
                     "trusting the peg." % entry["issuer"])
    lines.append("- This brief has no live price feed: tokenized-stock "
                 "prices come from the underlying share market, not from "
                 "the chain. Ticker Scout reports supply and headlines, "
                 "not a price.")
    lines.append("- U.S. users: the contest rules exclude projects that "
                 "enable trading for U.S. users. This tool is research "
                 "only and enables no trade.")
    if onchain["chain"] == "sepolia":
        lines.append("- Testnet: this token lives on Base Sepolia testnet. "
                     "Its numbers are play money with no market value.")
    lines.append("")
    lines.append("## Disclaimer")
    lines.append("")
    lines.append(DISCLAIMER)
    lines.append("")
    lines.append("_Generated by Ticker Scout %s. Research only._" % VERSION)
    return "\n".join(lines) + "\n"


def brief_markdown_to_text(md):
    """Strip markdown headings/bold for the plain-text brief."""
    text = re.sub(r"^#+\s*", "", md, flags=re.M)
    text = text.replace("**", "").replace("`", "")
    return text


# ---------------------------------------------------------------- watchlist

def watchlist_path(data_dir):
    return os.path.join(data_dir, "watchlist.json")


def load_watchlist(data_dir):
    path = watchlist_path(data_dir)
    if not os.path.exists(path):
        return {"tickers": []}
    with open(path) as fh:
        return json.load(fh)


def save_watchlist(data_dir, data):
    os.makedirs(data_dir, exist_ok=True)
    with open(watchlist_path(data_dir), "w") as fh:
        json.dump(data, fh, indent=2)


def watch_add(data_dir, ticker):
    ticker = ticker.upper()
    if ticker not in REGISTRY:
        raise SystemExit("unknown ticker %s (try: ticker_scout.py list)"
                         % ticker)
    data = load_watchlist(data_dir)
    if not any(t["ticker"] == ticker for t in data["tickers"]):
        data["tickers"].append({"ticker": ticker, "last_supply": None,
                                "last_block": None, "last_headlines": []})
    save_watchlist(data_dir, data)
    print("watching %s" % ticker)


def watch_check(data_dir, chain="base", fixture=False):
    """Re-read every watched ticker; report what changed vs last run."""
    data = load_watchlist(data_dir)
    alerts = []
    for item in data["tickers"]:
        ticker = item["ticker"]
        entry = REGISTRY[ticker]
        if fixture:
            onchain = dict(FIXTURES.get(ticker, {}))
            onchain.setdefault("chain", chain)
            headlines = []
        else:
            onchain = read_token(entry["chain"], entry["address"])
            headlines = fetch_news(entry["company"])
        changes = []
        if item.get("last_supply") is None:
            changes.append("first read: supply %s"
                           % onchain.get("total_supply"))
        elif onchain.get("total_supply") != item.get("last_supply"):
            changes.append("supply changed: %s -> %s"
                           % (item.get("last_supply"),
                              onchain.get("total_supply")))
        else:
            changes.append("supply unchanged: %s"
                           % onchain.get("total_supply"))
        old_titles = set(item.get("last_headlines") or [])
        new_titles = [h["title"] for h in headlines
                      if h["title"] not in old_titles]
        for t in new_titles:
            changes.append("new headline: %s" % t)
        item["last_supply"] = onchain.get("total_supply")
        item["last_block"] = onchain.get("block")
        item["last_headlines"] = [h["title"] for h in headlines]
        line = "%s: %s" % (ticker, "; ".join(changes))
        print(line)
        alerts.append(line)
    save_watchlist(data_dir, data)
    return alerts


# ---------------------------------------------------------------- CLI

def cmd_brief(args):
    ticker = args.ticker.upper()
    if args.chain == "sepolia":
        entry = dict(SEPOLIA_DEMO)
        label = "WETH (Sepolia testnet demo)"
    else:
        if ticker not in REGISTRY:
            raise SystemExit("unknown ticker %s (try: ticker_scout.py list)"
                             % ticker)
        entry = REGISTRY[ticker]
        label = ticker
    as_of = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    if args.fixture:
        onchain = dict(FIXTURES.get(ticker, {}))
        onchain.setdefault("chain", args.chain)
        onchain.setdefault("rpc", "fixture (offline)")
        headlines = [{"title": "Fixture headline: Tesla stock closes at a "
                               "5-month high, fueled by SpaceX merger talk",
                      "source": "Yahoo Finance (fixture)",
                      "pubDate": "Thu, 03 Dec 2026"}]
    else:
        onchain = read_token(entry["chain"], entry["address"])
        headlines = [] if args.chain == "sepolia" else fetch_news(entry["company"])
    md = build_brief(label if args.chain == "sepolia" else ticker,
                     entry, onchain, headlines, as_of)
    if args.chain == "sepolia":
        md = md.replace(
            "## What the token tracks",
            "## What this demo token is\n\n"
            "NOTE: no verified tokenized-stock contract exists on Base "
            "Sepolia as of Dec 3, 2026, so the testnet demo reads WETH — "
            "a real Sepolia token, not a stock. The mainnet registry "
            "(TSLA, CSPX, COIN, MSFT, GOOGL) holds the real tokenized "
            "stocks; use `--chain base` to read them.\n\n"
            "## What the token tracks", 1)
    out_dir = args.out or "briefs"
    os.makedirs(out_dir, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    md_path = os.path.join(out_dir, "%s-%s.md" % (ticker.lower(), stamp))
    txt_path = os.path.join(out_dir, "%s-%s.txt" % (ticker.lower(), stamp))
    with open(md_path, "w") as fh:
        fh.write(md)
    with open(txt_path, "w") as fh:
        fh.write(brief_markdown_to_text(md))
    print(md)
    print("---")
    print("wrote %s" % md_path)
    print("wrote %s" % txt_path)
    return md


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="ticker_scout",
        description="Research briefs for tokenized stocks on Base. "
                    "Read-only. No trading, no financial advice.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_list = sub.add_parser("list", help="show the tokenized-stock registry")
    p_list.set_defaults(func=lambda a: [
        print("%s: %s (%s), %s, %s" % (t, v["token"], v["company"],
                                       v["issuer"], v["address"]))
        for t, v in sorted(REGISTRY.items())])

    p_news = sub.add_parser("news", help="headlines for a ticker")
    p_news.add_argument("ticker")
    p_news.set_defaults(func=lambda a: [
        print("- %s (%s)" % (h["title"], h.get("source") or ""))
        for h in fetch_news(REGISTRY[a.ticker.upper()]["company"])])

    p_brief = sub.add_parser("brief", help="write a research brief")
    p_brief.add_argument("ticker")
    p_brief.add_argument("--chain", default="base",
                         choices=["base", "sepolia"])
    p_brief.add_argument("--out", default="briefs")
    p_brief.add_argument("--data-dir", default="data")
    p_brief.add_argument("--fixture", action="store_true",
                         help="offline fixture data (for tests/demos)")
    p_brief.set_defaults(func=cmd_brief)

    p_watch = sub.add_parser("watch", help="watchlist with change alerts")
    wsub = p_watch.add_subparsers(dest="watch_cmd", required=True)
    p_add = wsub.add_parser("add", help="add a ticker to the watchlist")
    p_add.add_argument("ticker")
    p_add.set_defaults(func=lambda a: watch_add(a.data_dir, a.ticker))
    p_check = wsub.add_parser("check", help="re-read watched tickers")
    p_check.add_argument("--chain", default="base",
                         choices=["base", "sepolia"])
    p_check.add_argument("--fixture", action="store_true")
    p_check.set_defaults(
        func=lambda a: watch_check(a.data_dir, a.chain, a.fixture))
    p_watch.add_argument("--data-dir", default="data")

    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
