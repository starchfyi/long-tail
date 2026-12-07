"""Build a long-tail Solana token snapshot.

Usage:
    python3 -m scanner.collect --pages 2 --limit 60 --out data/snapshot.json

Pipeline
--------
1. Pull ``solana-ecosystem`` markets for N pages (CoinGecko Pro when a key is
   available, public otherwise; see ``scanner.coingecko``).
2. Deduplicate by CoinGecko id and keep the long tail: global market-cap rank
   > 100, or market cap below the threshold (default $50m).
3. Resolve Solana mint addresses from CoinGecko's coin list.
4. Enrich up to ``--limit`` addressable tokens: batch DEX liquidity/volume from
   ``/onchain/networks/solana/tokens/multi/...`` and holder/authority metadata
   from ``/onchain/networks/solana/tokens/{address}/info``.
5. Score each token with the explainable rules in ``scanner.score`` and write
   an atomic JSON snapshot.  A failed page or token never aborts the run.

The API key is never written to the snapshot: only ``auth_mode`` ("pro" or
"public") is recorded.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
from datetime import datetime, timezone

from .coingecko import CoinGeckoClient
from .score import score_token

DEFAULT_OUT = os.path.join("data", "snapshot.json")


def _num(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number


def _rank(value):
    number = _num(value)
    return int(number) if number is not None else None


def _is_long_tail(token, rank_cutoff, mcap_threshold):
    rank = _rank(token.get("market_cap_rank"))
    market_cap = _num(token.get("market_cap"))
    if rank is None:
        return market_cap is not None and market_cap < mcap_threshold
    if rank > rank_cutoff:
        return True
    return market_cap is not None and market_cap < mcap_threshold


def _atomically_write(path, payload):
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    temporary = "%s.%d.tmp" % (path, os.getpid())
    with open(temporary, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    os.replace(temporary, path)


def _onchain_volume(attributes):
    volume = attributes.get("volume_usd")
    if isinstance(volume, dict):
        return _num(volume.get("h24"))
    return _num(volume)


def _build_row(token, address, onchain, info):
    market_cap = _num(token.get("market_cap"))
    fdv = _num(token.get("fully_diluted_valuation"))
    volume = _num(token.get("total_volume"))
    price = _num(token.get("current_price"))
    chg24 = _num(token.get("price_change_percentage_24h_in_currency"))
    if chg24 is None:
        chg24 = _num(token.get("price_change_percentage_24h"))
    chg7 = _num(token.get("price_change_percentage_7d_in_currency"))
    ath_change = _num(token.get("ath_change_percentage"))

    liquidity = _num((onchain or {}).get("total_reserve_in_usd"))
    dex_volume = _onchain_volume(onchain or {})
    onchain_market_cap = _num((onchain or {}).get("market_cap_usd"))
    onchain_fdv = _num((onchain or {}).get("fdv_usd"))
    if liquidity is None:
        liquidity = _num((onchain or {}).get("liquidity_usd"))
    if market_cap is None:
        market_cap = onchain_market_cap
    if fdv is None:
        fdv = onchain_fdv
    if volume is None:
        volume = dex_volume

    holders = (info or {}).get("holders") or {}
    distribution = holders.get("distribution_percentage") or {}
    top10 = _num(distribution.get("top_10"))
    holders_count = _num(holders.get("count"))
    info_summary = None
    if info:
        info_summary = {
            "holders_count": holders_count,
            "top10_holder_pct": top10,
            "developer_holding_pct": _num(info.get("developer_holding_percentage")),
            "mint_authority": info.get("mint_authority"),
            "freeze_authority": info.get("freeze_authority"),
            "is_honeypot": info.get("is_honeypot"),
            "gt_score": _num(info.get("gt_score")),
            "gt_verified": info.get("gt_verified"),
            "twitter": info.get("twitter_handle"),
            "website": (info.get("websites") or [None])[0],
        }

    turnover_volume = dex_volume if dex_volume is not None else volume
    ratio = None
    if turnover_volume is not None and liquidity not in (None, 0):
        ratio = turnover_volume / liquidity

    row = {
        "id": token.get("id"),
        "symbol": token.get("symbol"),
        "name": token.get("name"),
        "address": address,
        "price_usd": price,
        "market_cap": market_cap,
        "market_cap_rank": _rank(token.get("market_cap_rank")),
        "fdv_usd": fdv,
        "volume_24h": volume,
        "dex_volume_24h": dex_volume,
        "turnover_volume_usd": turnover_volume,
        "liquidity_usd": liquidity,
        "vol_liq_ratio": round(ratio, 4) if ratio is not None else None,
        "holders_count": int(holders_count) if holders_count is not None else None,
        "top10_holder_pct": top10,
        "price_change_24h": chg24,
        "price_change_7d": chg7,
        "ath_change_percentage": ath_change,
        "info": info_summary,
        "coingecko_url": "https://www.coingecko.com/en/coins/%s" % token.get("id"),
        "onchain_url": (
            "https://www.geckoterminal.com/solana/tokens/%s" % address if address else None
        ),
        "onchain": {
            "total_reserve_in_usd": liquidity,
            "volume_24h": dex_volume,
            "price_usd": _num((onchain or {}).get("price_usd")),
            "fdv_usd": onchain_fdv,
            "market_cap_usd": onchain_market_cap,
        },
    }
    row.update(score_token(row))
    return row


def _summary(rows):
    bands = {"solid": 0, "thin": 0, "risky": 0, "unknown": 0}
    for row in rows:
        band = row.get("band", "unknown")
        bands[band] = bands.get(band, 0) + 1
    known_scores = [row["score"] for row in rows if row.get("band") != "unknown"]
    liquidity = [row["liquidity_usd"] for row in rows if row.get("liquidity_usd") is not None]
    volume = [row["volume_24h"] for row in rows if row.get("volume_24h") is not None]
    return {
        "tokens": len(rows),
        "scored": len(known_scores),
        "bands": bands,
        "median_score": round(statistics.median(known_scores), 1) if known_scores else None,
        "mean_score": round(statistics.mean(known_scores), 1) if known_scores else None,
        "total_liquidity_usd": round(sum(liquidity), 2),
        "total_volume_24h_usd": round(sum(volume), 2),
        "with_liquidity": len(liquidity),
        "with_holder_data": sum(1 for row in rows if row.get("top10_holder_pct") is not None),
    }


def collect(
    pages=2,
    per_page=250,
    limit=60,
    out=DEFAULT_OUT,
    cache_dir=os.path.join("data", "cache"),
    cache_ttl=3600,
    max_per_minute=None,
    rank_cutoff=100,
    mcap_threshold=50_000_000.0,
    fetch_info=True,
):
    started = time.monotonic()
    client = CoinGeckoClient(
        cache_dir=cache_dir,
        cache_ttl=cache_ttl,
        max_per_minute=max_per_minute,
    )
    notes = [
        "auth_mode=%s (key is never written to this snapshot)" % client.auth_mode,
        "cache_dir=%s; cache_ttl=%ss" % (cache_dir, cache_ttl),
    ]

    print(
        "[collect] auth=%s, pages=%d, per_page=%d, limit=%d"
        % (client.auth_mode, pages, per_page, limit),
        file=sys.stderr,
    )
    markets = client.fetch_markets(pages=pages, per_page=per_page)
    tokens = markets["tokens"]
    if not tokens:
        print(
            "[collect] no market data returned; leaving any existing snapshot untouched",
            file=sys.stderr,
        )
        for error in markets["errors"]:
            print("[collect] " + error, file=sys.stderr)
        return 2

    notes.append(
        "markets: %d/%d pages ok, %d unique tokens"
        % (markets["pages_succeeded"], markets["pages_requested"], len(tokens))
    )
    for error in markets["errors"]:
        notes.append("market page error: " + error)

    long_tail = [
        token for token in tokens
        if _is_long_tail(token, rank_cutoff, mcap_threshold)
    ]
    notes.append(
        "long tail: rank > %d or market cap < $%s -> %d of %d tokens"
        % (rank_cutoff, "{:,.0f}".format(mcap_threshold), len(long_tail), len(tokens))
    )

    address_map = client.solana_address_map()
    notes.append("coin list: %d Solana mints resolved" % len(address_map))

    # Enrich the most established end of the long tail first: this keeps scores
    # meaningful at small --limit values, while the snapshot itself is ordered
    # by market-cap rank descending (deepest tail first).
    addressable = [
        token for token in long_tail if address_map.get(token.get("id"))
    ]
    addressable.sort(
        key=lambda token: (
            token.get("market_cap_rank") is None,
            _rank(token.get("market_cap_rank")) or 10**9,
            -(_num(token.get("market_cap")) or 0.0),
        )
    )
    limit = max(0, int(limit))
    selected = addressable[:limit]
    skipped_address = len(long_tail) - len(addressable)
    notes.append(
        "selected %d of %d addressable long-tail tokens for enrichment (%d lack a Solana address)"
        % (len(selected), len(addressable), skipped_address)
    )
    if len(addressable) < limit:
        notes.append(
            "limit not reached: only %d addressable tokens in the fetched pages"
            % len(addressable)
        )

    addresses = [address_map[token["id"]] for token in selected]
    print(
        "[collect] fetching onchain liquidity for %d tokens in batches..." % len(addresses),
        file=sys.stderr,
    )
    onchain_map, batch_errors = client.fetch_onchain_tokens(addresses)
    notes.append(
        "onchain liquidity: %d/%d tokens covered" % (len(onchain_map), len(addresses))
    )
    for error in batch_errors:
        notes.append("onchain batch error: " + error)

    info_map = {}
    info_failures = 0
    if fetch_info and addresses:
        print(
            "[collect] fetching holder/authority info for %d tokens..." % len(addresses),
            file=sys.stderr,
        )
        for index, address in enumerate(addresses, start=1):
            info = client.fetch_onchain_token_info(address)
            if info:
                info_map[address] = info
            else:
                info_failures += 1
            if index % 25 == 0 or index == len(addresses):
                print(
                    "[collect] info %d/%d (%d ok)" % (index, len(addresses), len(info_map)),
                    file=sys.stderr,
                )
        notes.append(
            "holder info: %d/%d tokens covered" % (len(info_map), len(addresses))
        )
        if info_failures:
            notes.append("%d token info lookups failed (not fatal)" % info_failures)

    rows = []
    for token in selected:
        address = address_map.get(token.get("id"))
        row = _build_row(
            token,
            address,
            onchain_map.get(address) if address else None,
            info_map.get(address) if address else None,
        )
        rows.append(row)

    # Snapshot order: deepest tail first, exactly as the scanner's long-tail
    # filter defines it.  Unknown ranks go last.
    rows.sort(
        key=lambda row: (
            row.get("market_cap_rank") is None,
            -(row.get("market_cap_rank") or 0),
        )
    )

    summary = _summary(rows)
    duration = round(time.monotonic() - started, 1)
    snapshot = {
        "schema_version": 1,
        "project": "long-tail",
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "duration_seconds": duration,
        "source": {
            "api": "CoinGecko v3",
            "auth_mode": client.auth_mode,
            "markets_endpoint": "/coins/markets?category=solana-ecosystem",
            "onchain_endpoints": [
                "/onchain/networks/solana/tokens/multi/{addresses}",
                "/onchain/networks/solana/tokens/{address}/info",
            ],
            "category": "solana-ecosystem",
            "rank_cutoff": rank_cutoff,
            "mcap_threshold_usd": mcap_threshold,
        },
        "params": {
            "pages": pages,
            "per_page": per_page,
            "limit": limit,
            "cache_ttl": cache_ttl,
            "max_per_minute": client.limiter.max_per_minute,
            "request_count": client.request_count,
        },
        "summary": summary,
        "api_notes": notes + client.notes,
        "rows": rows,
    }
    _atomically_write(out, snapshot)

    print(
        "[collect] wrote %s: %d rows, bands=%s, median=%s, %.1fs"
        % (out, len(rows), summary["bands"], summary["median_score"], duration),
        file=sys.stderr,
    )
    return 0


def build_parser():
    parser = argparse.ArgumentParser(
        description="Scan long-tail Solana tokens and write data/snapshot.json"
    )
    parser.add_argument("--pages", type=int, default=2, help="market pages to fetch (default: 2)")
    parser.add_argument("--per-page", type=int, default=250, help="tokens per page, max 250")
    parser.add_argument(
        "--limit", type=int, default=60, help="max tokens to enrich with onchain calls"
    )
    parser.add_argument("--out", default=DEFAULT_OUT, help="snapshot output path")
    parser.add_argument("--cache-dir", default=os.path.join("data", "cache"))
    parser.add_argument("--cache-ttl", type=int, default=3600, help="cache TTL in seconds")
    parser.add_argument(
        "--max-per-minute",
        type=int,
        default=None,
        help="override request rate (default: 180 pro / 20 public)",
    )
    parser.add_argument(
        "--rank-cutoff", type=int, default=100, help="long tail starts after this rank"
    )
    parser.add_argument(
        "--mcap-threshold",
        type=float,
        default=50_000_000.0,
        help="also treat tokens below this market cap as long tail",
    )
    parser.add_argument(
        "--no-info",
        action="store_true",
        help="skip holder/authority info calls (liquidity-only enrichment)",
    )
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return collect(
            pages=args.pages,
            per_page=args.per_page,
            limit=args.limit,
            out=args.out,
            cache_dir=args.cache_dir,
            cache_ttl=args.cache_ttl,
            max_per_minute=args.max_per_minute,
            rank_cutoff=args.rank_cutoff,
            mcap_threshold=args.mcap_threshold,
            fetch_info=not args.no_info,
        )
    except KeyboardInterrupt:
        print("[collect] interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
