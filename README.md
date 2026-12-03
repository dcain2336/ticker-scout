# Ticker Scout

A research agent for tokenized stocks on Base. Give it a ticker; it pulls
read-only onchain data from a public Base RPC endpoint (no API key, no
wallet, no funding, no transactions) plus public news headlines, and writes
a plain-English research brief: what the token tracks, its onchain supply,
recent headlines, and the risks. It also keeps a watchlist and flags
changes (supply moves, new headlines) between runs.

**Research and briefs only.** No trading, no token launch, no financial
advice. Built Dec 2026 for the Base Stocks Maxxing Builder Quest,
Agentic Stock Finance track.

## Quick Start (5-minute clean-clone test)

```bash
git clone https://github.com/dcain2336/ticker-scout.git
cd ticker-scout
python3 --version        # needs 3.10+; stdlib only, nothing to install
python3 -m unittest discover -s tests        # 14 tests, no network needed
python3 ticker_scout.py list                 # the tokenized-stock registry
python3 ticker_scout.py brief TSLA           # live brief, Base mainnet
python3 ticker_scout.py brief WETH --chain sepolia   # testnet demo brief
python3 ticker_scout.py watch --data-dir data add TSLA
python3 ticker_scout.py watch --data-dir data check  # re-read, flag changes
```

No pip install, no API keys, no wallet. If the live `brief` fails, the
public RPC endpoint is likely having a bad minute — retry; the app falls
back across two endpoints per chain. `brief TSLA --fixture` runs fully
offline on bundled fixture data.

## What it does

- `list` — the registry: 5 real tokenized-stock contracts on Base mainnet
  (TSLA→TSLAc by Coinbase; CSPX→bCSPX, COIN→bCOIN, MSFT→bMSFT,
  GOOGL→bGOOGL by Backed). Every address was verified live Dec 3, 2026:
  contract code present + `name()`/`symbol()`/`decimals()`/`totalSupply()`
  answered over RPC.
- `brief TICKER` — reads the token contract (name, symbol, decimals, total
  supply) at the current block, fetches the top 3 Google News headlines for
  the underlying company, and writes `briefs/<ticker>-<date>.md` + `.txt`.
  Every number is stamped with chain, block, RPC endpoint, and UTC time.
- `brief WETH --chain sepolia` — the testnet demo. **No verified
  tokenized-stock contract exists on Base Sepolia** (checked Dec 3, 2026),
  so the testnet brief reads WETH, a real Sepolia token, and says plainly
  that it is not a stock. The real tokenized stocks live in the mainnet
  registry; use `--chain base` (the default) to read them.
- `watch add / watch check` — a JSON watchlist (`data/watchlist.json`).
  `check` re-reads each ticker and prints what changed: supply moves and
  new headlines. Seeded with TSLA and CSPX.
- `news TICKER` — headlines only.

## Real numbers (Dec 3, 2026, live runs)

Reproduce with the commands above; block numbers move as the chain does.

| Ticker | Token | Supply (live read) | Block |
| --- | --- | --- | --- |
| TSLA | TSLAc (Coinbase) | 6,233.92447687 | 65604913 |
| CSPX | bCSPX (Backed) | 10,000.0 | 65605001 |
| WETH (Sepolia demo) | WETH | 17,056.21 | 66947739 |

## Limitations

1. **Traction is a lottery ticket.** The Agentic Stock Finance track is
   reported to weight real onchain usage/traction heavily (about half the
   score, unverified — the quest page does not publish per-track weights).
   A solo research tool shipped in two days has no traction. Expect no win;
   this is a lottery ticket. What would fix it: real users running briefs
   onchain over weeks, which a 2-day build cannot manufacture.
2. **No live price feed.** Tokenized-stock prices come from the underlying
   share market, not from the chain, and the no-key quote sources tried
   (Yahoo Finance chart API: 429; Stooq CSV: 404) did not work from this
   environment. The brief reports supply and headlines, not a price.
   What would fix it: a keyed market-data provider or a DEX pool read.
3. **Thin testnet story.** No tokenized-stock contract could be verified on
   Base Sepolia, so the testnet demo is WETH, not a stock. The real
   tokenized stocks are mainnet contracts, read read-only.
   What would fix it: an issuer deploying a testnet tokenized stock, or a
   verified Sepolia deployment surfacing.
4. **Public RPC flakiness.** The free endpoints occasionally drop
   connections mid-response; the app retries 4× per endpoint and falls back
   across two endpoints per chain, but a bad minute can still fail a run.
   What would fix it: a dedicated RPC endpoint.

## Lineage

Built Dec 3, 2026 by David Cain (dcain2336) for the Base Stocks Maxxing
Builder Quest, Agentic Stock Finance track. Python stdlib only. Testnet
demo only; no wallet funding, no keys, no spending.
