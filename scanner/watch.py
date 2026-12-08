"""Unattended watcher: rescan on a timer and append a grounded brief.

This is the "acts on its own" half of long-tail. Run it in a loop and it will
refresh the snapshot, diff it against the previous run, and append one JSON
line per notable change to data/briefs.jsonl. Every event carries the numbers
that triggered it, so a brief is never a guess.

    python3 -m scanner.watch --interval 900 --limit 80
    python3 -m scanner.watch --once          # one pass, useful for cron

No LLM, no external service: just the same CoinGecko data the scanner uses.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone

from .collect import DEFAULT_OUT, collect

DEFAULT_BRIEFS = os.path.join("data", "briefs.jsonl")


def _num(value):
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _key(row):
    for field in ("address", "id", "symbol"):
        value = row.get(field)
        if value:
            return str(value)
    return None


def _index(snapshot):
    rows = (snapshot or {}).get("rows") or []
    out = {}
    for row in rows:
        key = _key(row)
        if key:
            out[key] = row
    return out


def diff_snapshots(previous, current, score_delta=8.0, liquidity_delta=0.35):
    """Return the notable events between two snapshots.

    Pure function so it can be tested without touching the network. Each event
    is ``{kind, symbol, detail, before, after}`` where ``before``/``after`` are
    the actual numbers, never an interpretation.
    """
    prev = _index(previous)
    cur = _index(current)
    events = []

    for key, row in cur.items():
        old = prev.get(key)
        symbol = row.get("symbol") or key
        score = _num(row.get("score"))
        band = row.get("band")
        if old is None:
            events.append({
                "kind": "entered",
                "symbol": symbol,
                "detail": "new to the long-tail set",
                "before": None,
                "after": {"score": score, "band": band},
            })
            continue

        old_score = _num(old.get("score"))
        old_band = old.get("band")
        if old_band != band:
            events.append({
                "kind": "band",
                "symbol": symbol,
                "detail": "band changed",
                "before": old_band,
                "after": band,
            })
        if score is not None and old_score is not None and abs(score - old_score) >= score_delta:
            events.append({
                "kind": "score",
                "symbol": symbol,
                "detail": "score moved %.0f -> %.0f" % (old_score, score),
                "before": old_score,
                "after": score,
            })
        old_liq = _num(old.get("liquidity_usd"))
        new_liq = _num(row.get("liquidity_usd"))
        if old_liq and new_liq is not None:
            change = (new_liq - old_liq) / old_liq
            if abs(change) >= liquidity_delta:
                events.append({
                    "kind": "liquidity",
                    "symbol": symbol,
                    "detail": "onchain liquidity %+.0f%%" % (change * 100),
                    "before": old_liq,
                    "after": new_liq,
                })

    for key, row in prev.items():
        if key not in cur:
            events.append({
                "kind": "dropped",
                "symbol": row.get("symbol") or key,
                "detail": "left the long-tail set",
                "before": row.get("band"),
                "after": None,
            })
    return events


def brief_text(events, current):
    rows = (current or {}).get("rows") or []
    generated = (current or {}).get("generated_at") or "now"
    if not events:
        return "%s: %d tokens scanned, no material change in score, band or liquidity." % (generated, len(rows))
    counts = {}
    for event in events:
        counts[event["kind"]] = counts.get(event["kind"], 0) + 1
    parts = []
    for kind in ("band", "score", "liquidity", "entered", "dropped"):
        if counts.get(kind):
            parts.append("%d %s" % (counts[kind], kind))
    return "%s: %d tokens scanned, %d notable change(s): %s." % (
        generated, len(rows), len(events), ", ".join(parts)
    )


def _load(path):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def _append(path, record):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def one_pass(args, previous):
    before = previous if previous is not None else _load(args.out)
    code = collect(
        pages=args.pages,
        limit=args.limit,
        out=args.out,
        cache_dir=args.cache_dir,
        rank_cutoff=args.rank_cutoff,
        mcap_threshold=args.mcap_threshold,
        fetch_info=not args.no_info,
    )
    if code != 0:
        return before
    current = _load(args.out)
    if current is None:
        return before
    events = diff_snapshots(before, current, args.score_delta, args.liquidity_delta)
    recorded = {
        "generated_at": current.get("generated_at"),
        "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "tokens": len(current.get("rows") or []),
        "events": events,
        "brief": brief_text(events, current),
    }
    _append(args.briefs, recorded)
    print(recorded["brief"], file=sys.stderr)
    for event in events[:12]:
        print("  %-9s %-12s %s" % (event["kind"], event["symbol"], event["detail"]), file=sys.stderr)
    return current


def build_parser():
    parser = argparse.ArgumentParser(description="watch long-tail on a timer and append grounded briefs")
    parser.add_argument("--interval", type=int, default=900, help="seconds between scans (default: 900)")
    parser.add_argument("--once", action="store_true", help="run one pass and exit (cron friendly)")
    parser.add_argument("--pages", type=int, default=2)
    parser.add_argument("--limit", type=int, default=80)
    parser.add_argument("--out", default=DEFAULT_OUT)
    parser.add_argument("--briefs", default=DEFAULT_BRIEFS)
    parser.add_argument("--cache-dir", default=os.path.join("data", "cache"))
    parser.add_argument("--score-delta", type=float, default=8.0)
    parser.add_argument("--liquidity-delta", type=float, default=0.35)
    parser.add_argument("--rank-cutoff", type=int, default=100)
    parser.add_argument("--mcap-threshold", type=float, default=50_000_000.0)
    parser.add_argument("--no-info", action="store_true", help="skip the per-token info endpoint")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    previous = None
    if args.once:
        one_pass(args, previous)
        return 0
    print("[watch] scanning every %ds, briefs -> %s" % (args.interval, args.briefs), file=sys.stderr)
    while True:
        previous = one_pass(args, previous)
        try:
            time.sleep(args.interval)
        except KeyboardInterrupt:
            print("[watch] stopped", file=sys.stderr)
            return 0


if __name__ == "__main__":
    raise SystemExit(main())
