# long-tail

solana token intelligence for the part of the market nobody covers.

most solana tokens sit far outside the top 100 by market cap. there are
thousands of them, the listings are noisy, and "is this real?" usually gets
answered with a screenshot of a chart. **long-tail** scans the solana ecosystem,
keeps the tokens the majors page never shows, and turns public coingecko data
into one explainable 0–100 survivability score per token.

it is a scanner, a static dashboard, and a tiny rule-based agent. no llm, no
wallet connection, no key in the browser.

![long-tail dashboard](docs/screenshot.png)

**demo:** live dashboard at <https://starch.fyi/longtail/> · 85-second walkthrough at <https://starch.fyi/longtail/demo.mp4> · mirror at <https://starch.fyi/git/long-tail.git>

```
+------------------+      +-------------------+      +------------------+
| coingecko markets| ---> | onchain liquidity | ---> | explainable score|
| solana-ecosystem |      | holders, volume   |      | 7 fixed weights  |
+------------------+      +-------------------+      +------------------+
                                                             |
                                      data/snapshot.json ---> web dashboard
                                                             + chat agent
```

## the problem

the tokens with the most interesting risk/reward are exactly the ones with the
least reliable public information. a token can have a $40m market cap and $9k of
real dex liquidity; another can print $2m of "volume" against a $20k pool. both
look alive on a price chart. the long tail is where survivability signals matter
most, and where they are hardest to read.

this project makes the signals explicit:

- how deep is the actual onchain liquidity?
- how much trading happens relative to that liquidity (and is the ratio absurd)?
- is the market cap backed by pools, or is it mostly air?
- how volatile has price been over 24h and 7d?
- how far below its all-time high is it?
- who holds the supply, and do mint/freeze authorities still exist?
- how complete is the data we actually have?

## what the score means

the score is **not** a price prediction and not investment advice. it is a
survivability/legitimacy heuristic: higher means more independent signals agree
that there is a real, liquid market with a plausible holder base.

| component | weight | what it measures | formula |
|---|---:|---|---|
| liquidity depth | 25 | onchain dex reserve | `clamp(log10(1 + reserve/1000) / log10(10001), 0, 1)` |
| volume / liquidity turnover | 15 | 24h dex volume ÷ liquidity | `exp(-((log10(turnover) - log10(0.5))²) / (2 × 0.8²))`; >10x flagged |
| market cap vs liquidity | 15 | how much of the cap is pool-backed | `1 - (log10(cap/liq) - log10(5)) / (log10(200) - log10(5))`, clamped |
| 24h / 7d volatility | 10 | absolute price change | `clamp(1 - (0.4×|24h| + 0.6×|7d|)/40, 0, 1)` |
| drawdown from ath | 10 | distance below all-time high | `clamp(1 - |min(0, ath_change)|/95, 0, 1)` |
| holder concentration | 15 | top-10 wallet share | `clamp((90 - top10_pct)/70, 0, 1)` |
| data completeness | 10 | expected fields present | `present / 10` |

missing inputs are **not** treated as zero. the score is a weighted average over
the components that are available, then a coverage penalty is applied:

```
coverage = sum(available weights) / 100
raw      = 100 × sum(weight × subscore) / sum(available weights)
score    = round(raw × (0.60 + 0.40 × coverage))
```

bands:

| band | rule | meaning |
|---|---|---|
| solid | score ≥ 70 | several independent signals agree |
| thin | 45 ≤ score < 70 | real but shallow; exits need care |
| risky | score < 45 | weak or missing survivability signals |
| unknown | liquidity missing or coverage < 50% | cannot be verified from this data |

every row in the snapshot carries `components` (weight, raw value, subscore,
points, human reason), `flags`, and `reasons`, so a score can be audited without
re-running anything.

## what is in the snapshot

`data/snapshot.json` contains:

- `generated_at`, `duration_seconds`, `source`, `params`, `summary`
- `api_notes` — page coverage, enrichment counts, failures (never secrets)
- `rows[]` — the long-tail tokens, each with market fields, onchain liquidity,
  dex volume, holder concentration, authorities, score/band, per-component
  explanations and flags

the scanner keeps long-tail tokens (global rank > 100 **or** market cap below
$50m), resolves their solana mint addresses, enriches up to `--limit` tokens with
two onchain endpoints, and writes the file atomically. if a page or a token
fails, the run keeps going with whatever succeeded.

## run it

requirements: python 3.10+, standard library only. no `pip install`.

```bash
make test     # python3 -m unittest discover -s tests -v
make scan     # 3 pages / 300 lookups with a key; 1 page / 60 on public
make serve    # python3 -m http.server 8080
```

open <http://localhost:8080/web/>. the dashboard loads `../data/snapshot.json`
from the same origin. if no snapshot exists it shows a bundled sample and a
"run the scanner" notice.

quick scan (fewer lookups):

```bash
python3 -m scanner.collect --pages 1 --limit 8 --out data/snapshot.json
```

useful flags:

```text
--pages N            market pages, 250 tokens/page (default 2; make scan uses 3)
--per-page N         max 250
--limit N            max tokens enriched with onchain calls (default 60)
--out PATH           snapshot path (default data/snapshot.json)
--rank-cutoff N      long tail starts after this global rank (default 100)
--mcap-threshold N   also include tokens below this market cap (default 50m)
--cache-ttl N        disk cache ttl in seconds (default 3600)
--max-per-minute N   request rate override
--no-info            skip holder/authority calls
```

### api key / pro mode

the scanner uses the CoinGecko **Analyst/Pro** endpoint when a key is present:

1. `COINGECKO_KEY` environment variable, or
2. `~/.starch-accounts/coingecko` (one line, `chmod 600`)

with a key it calls `https://pro-api.coingecko.com/api/v3` and sends
`x-cg-pro-api-key`; the Analyst plan allows deeper scans (the Makefile runs 3
pages and 300 enrichments). without a key it calls the public
`https://api.coingecko.com/api/v3` with no auth header, at a gentler rate.

the key is only ever an HTTP header. it is **never** written to `data/cache/`,
`data/snapshot.json`, the dashboard, logs, or git. only `auth_mode=pro|public` is
recorded. `.env`, `*.key`, and `.starch-accounts/` are gitignored. if a pro key is
rejected the client falls back to the public API automatically.

requests are spaced by a rate limiter, jittered, retried with exponential
backoff on 429/5xx/network errors, and cached on disk under `data/cache/`
(cache entries contain no credentials).

## ask the agent

the chat box is a dependency-free JS port of `scanner/agent.py`. the same rules
run in python:

```python
from scanner.agent import answer_query
import json

snapshot = json.load(open("data/snapshot.json"))
result = answer_query(snapshot, "which tokens have volume/liquidity above 3")
print(result["answer"])
for row in result["rows"]:
    print(row["symbol"], row["score"], row["band"])
```

supported queries (case/punctuation tolerant):

```text
show me the 5 highest scoring tokens
highest scoring tokens
which tokens have volume/liquidity above 3
vol/liq > 3.5x
tokens priced under $0.01
liquidity above $1m
market cap under $10m
score above 60
how many risky tokens are there
show me the thin tokens
what is the score of bonk
is bonk real
why is bonk risky
tell me about wif
```

`answer_query` returns `{answer, rows, intent, query}`. no network, no model
calls.

## watch it unattended

the scanner can run itself. `scanner/watch.py` refreshes the snapshot on a
timer, diffs it against the previous run, and appends one grounded brief per
pass to `data/briefs.jsonl`. every event carries the numbers that triggered it
(band change, score delta, liquidity move, token entering or leaving the set),
so a brief is a record of data, not a guess.

```bash
make watch                                   # every 15 minutes
python3 -m scanner.watch --once              # one pass, cron friendly
python3 -m scanner.watch --interval 3600 --limit 120
```

cron example:

```cron
*/15 * * * * cd /path/to/long-tail && python3 -m scanner.watch --once >> watch.log 2>&1
```

the diff logic (`diff_snapshots`, `brief_text`) is pure and covered by tests, so
it can be pointed at any two snapshots without touching the network. this is the
"acts on its own" layer: no llm, no chat surface, just a loop that looks at the
market and writes down what changed with the receipts attached.

## dashboard

- dark, lowercase, responsive (table becomes cards on phones)
- header summary: token count, median score, band counts, total dex liquidity
- filters: minimum score, band, symbol/name/address search
- sortable columns: symbol, price, mcap, volume, liquidity, vol/liq, score, band
- chat box with the in-browser agent and a compact result set
- score meter per row; unknown rows stay visibly unknown

## limitations (honest)

- **coingecko coverage is incomplete.** some tokens have no solana mint mapping,
  no market page, or no onchain pool record. those rows are skipped or marked
  `unknown`; they are not silently scored as safe.
- **liquidity is a proxy.** `total_reserve_in_usd` is the reserve reported across
  indexed dex pools, not a depth curve or slippage estimate. a $1m reserve can
  still be a single pool with a narrow range.
- **turnover can be misleading.** the score uses onchain 24h dex volume when
  available, falling back to coin gecko's aggregate volume. high turnover is
  flagged as possible wash trading, not proven wash trading.
- **holders are not sybil-checked.** top-10 concentration comes from the onchain
  info endpoint. exchange wallets, locked treasuries and team vesting can look
  concentrated for legitimate reasons; the flag is a prompt, not a verdict.
- **no full onchain holder analysis yet.** no wallet clustering, no vesting
  schedules, no LP-lock verification, no mint/freeze transaction history, no
  contract audit. those are the next layer.
- **snapshots are point-in-time.** scores move with price, volume and holders.
  the committed snapshot is a demo, not live data.
- **not financial advice.** the tool describes signals; it does not tell you to
  buy or sell anything.

## tests

stdlib `unittest`, no pytest:

```bash
python3 -m unittest discover -s tests -v
```

the suite covers scoring monotonicity, missing-data handling, band
classification, aliases for raw coingecko fields, and tolerant agent queries
against a fixture snapshot.

## license

MIT © 2026 starch. see [LICENSE](LICENSE).
