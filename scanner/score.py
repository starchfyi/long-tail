"""Explainable 0-100 survivability score for a long-tail Solana token.

The score is deliberately simple: seven components, fixed weights, no
machine learning, no hidden model.  Every point in the final score belongs to
a component that can be printed next to its raw input.  Missing inputs are not
silently treated as zero: a weighted average is taken over the components that
are actually available, then a coverage penalty is applied so a token with
very little data cannot look as safe as a fully observed one.

Component weights (sum = 100)
-----------------------------
liquidity_depth        25   log-scaled onchain reserve / DEX liquidity
turnover_quality       15   DEX 24h volume / liquidity, log-Gaussian around 0.5x
market_cap_liquidity   15   market cap (or FDV) / liquidity, lower is better
volatility             10   weighted |24h| and |7d| price change
ath_drawdown           10   distance below all-time high
holder_concentration   15   top-10 holder share; lower is better
data_completeness      10   fraction of expected fields actually present

Formula details
---------------
liquidity_depth     clamp(log10(1 + reserve/1000) / log10(1 + 10000), 0, 1)
                    $1k -> ~0.08, $100k -> 0.50, $1m -> 0.75, $10m+ -> 1.0
turnover_quality    exp(-((log10(turnover) - log10(0.5))^2) / (2 * 0.8^2))
                    peaks at 0.5x; 3x -> 0.62; 20x -> ~0.15; >10x is flagged
market_cap_liquidity 1 - (log10(ratio)-log10(5))/(log10(200)-log10(5))
                    <=5x -> 1.0; 50x -> ~0.38; >=200x -> 0
volatility          clamp(1 - (0.4*|chg24| + 0.6*|chg7|)/40, 0, 1)
ath_drawdown        clamp(1 - abs(min(0, ath_change_pct))/95, 0, 1)
holder_concentration clamp((90 - top10_pct)/70, 0, 1)
                    <=20% -> 1.0; 55% -> 0.50; >=90% -> 0
data_completeness   present_fields / 10

Final score
-----------
    raw       = 100 * sum(weight_i * subscore_i) / sum(weight_i available)
    coverage  = sum(weight_i available) / 100
    score     = round(raw * (0.60 + 0.40 * coverage))

Bands
-----
    unknown   liquidity is missing, or coverage < 0.50
    solid     score >= 70
    thin      45 <= score < 70
    risky     score < 45
"""

from __future__ import annotations

import math

WEIGHTS = {
    "liquidity_depth": 25,
    "turnover_quality": 15,
    "market_cap_liquidity": 15,
    "volatility": 10,
    "ath_drawdown": 10,
    "holder_concentration": 15,
    "data_completeness": 10,
}

COMPONENT_LABELS = {
    "liquidity_depth": "liquidity depth",
    "turnover_quality": "volume / liquidity turnover",
    "market_cap_liquidity": "market cap vs liquidity",
    "volatility": "24h / 7d volatility",
    "ath_drawdown": "drawdown from ATH",
    "holder_concentration": "holder concentration",
    "data_completeness": "data completeness",
}


def _clamp(value, low=0.0, high=1.0):
    return max(low, min(high, value))


def _num(value):
    """Coerce numeric strings (CoinGecko sends huge decimal strings) to float."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(number) or math.isinf(number):
        return None
    return number


def _first(token, *paths):
    """Return the first present numeric value at any dotted path."""
    for path in paths:
        current = token
        for part in path.split("."):
            if isinstance(current, dict) and part in current:
                current = current[part]
            else:
                current = None
                break
        number = _num(current)
        if number is not None:
            return number
    return None


def _extract(token):
    """Normalise the handful of aliases used by snapshots and fixtures."""
    liquidity = _first(
        token,
        "liquidity_usd",
        "total_reserve_in_usd",
        "onchain.total_reserve_in_usd",
        "onchain.liquidity_usd",
    )
    volume = _first(
        token,
        "turnover_volume_usd",
        "dex_volume_24h",
        "volume_24h",
        "total_volume",
        "onchain.volume_usd.h24",
    )
    market_cap = _first(
        token,
        "market_cap",
        "market_cap_usd",
        "onchain.market_cap_usd",
    )
    fdv = _first(
        token,
        "fdv_usd",
        "fully_diluted_valuation",
        "onchain.fdv_usd",
    )
    chg24 = _first(
        token,
        "price_change_24h",
        "price_change_percentage_24h",
        "price_change_percentage_24h_in_currency",
    )
    chg7 = _first(
        token,
        "price_change_7d",
        "price_change_percentage_7d",
        "price_change_percentage_7d_in_currency",
    )
    ath_change = _first(
        token,
        "ath_change_percentage",
        "ath_change_pct",
    )
    holders_count = _first(
        token,
        "holders_count",
        "holders.count",
        "info.holders_count",
    )
    top10 = _first(
        token,
        "top10_holder_pct",
        "holders.distribution_percentage.top_10",
        "info.top10_holder_pct",
    )
    price = _first(token, "price_usd", "current_price", "onchain.price_usd")
    rank = _first(token, "market_cap_rank")
    return {
        "liquidity": liquidity,
        "volume": volume,
        "market_cap": market_cap,
        "fdv": fdv,
        "chg24": chg24,
        "chg7": chg7,
        "ath_change": ath_change,
        "holders_count": holders_count,
        "top10": top10,
        "price": price,
        "rank": rank,
    }


def _component(label_key, available, subscore, value, reason):
    weight = WEIGHTS[label_key]
    subscore = _clamp(subscore) if available else None
    points = round(weight * subscore, 2) if available else 0.0
    return {
        "label": COMPONENT_LABELS[label_key],
        "weight": weight,
        "available": bool(available),
        "value": value,
        "subscore": round(subscore, 4) if available else None,
        "points": points,
        "reason": reason,
    }


def _liquidity_component(values):
    liquidity = values["liquidity"]
    if liquidity is None:
        return _component(
            "liquidity_depth", False, None, None, "no onchain liquidity data"
        )
    if liquidity <= 0:
        return _component(
            "liquidity_depth", True, 0.0, liquidity, "liquidity is $0 (no live pools)"
        )
    subscore = _clamp(math.log10(1 + liquidity / 1000.0) / math.log10(10001.0))
    return _component(
        "liquidity_depth",
        True,
        subscore,
        liquidity,
        "onchain liquidity %s (depth %.2f/1)" % (_money(liquidity), subscore),
    )


def _turnover_component(values):
    liquidity, volume = values["liquidity"], values["volume"]
    if liquidity is None or volume is None:
        return _component(
            "turnover_quality", False, None, None, "missing volume or liquidity"
        )
    if liquidity <= 0:
        return _component(
            "turnover_quality", True, 0.0, None, "no liquidity to turn over"
        )
    turnover = volume / liquidity
    if turnover <= 0:
        return _component(
            "turnover_quality", True, 0.0, turnover, "zero 24h volume"
        )
    centre = math.log10(0.5)
    subscore = math.exp(-((math.log10(turnover) - centre) ** 2) / (2 * 0.8**2))
    if turnover > 10:
        note = " — absurdly high, possible wash trading"
    elif turnover < 0.01:
        note = " — almost no trading relative to liquidity"
    else:
        note = ""
    return _component(
        "turnover_quality",
        True,
        subscore,
        turnover,
        "%.2fx 24h volume/liquidity%s" % (turnover, note),
    )


def _mcap_liquidity_component(values):
    liquidity = values["liquidity"]
    market_cap = values["market_cap"] if values["market_cap"] is not None else values["fdv"]
    source = "market cap" if values["market_cap"] is not None else "FDV"
    if liquidity is None or market_cap is None or liquidity <= 0 or market_cap <= 0:
        return _component(
            "market_cap_liquidity", False, None, None, "missing market cap or liquidity"
        )
    ratio = market_cap / liquidity
    low, high = math.log10(5.0), math.log10(200.0)
    subscore = _clamp(1.0 - (math.log10(max(ratio, 0.0001)) - low) / (high - low))
    return _component(
        "market_cap_liquidity",
        True,
        subscore,
        ratio,
        "%s/liquidity %.1fx (%.1f%% of cap backed by pool reserves)"
        % (source, ratio, 100.0 / ratio if ratio > 0 else 0.0),
    )


def _volatility_component(values):
    chg24, chg7 = values["chg24"], values["chg7"]
    if chg24 is None and chg7 is None:
        return _component(
            "volatility", False, None, None, "missing 24h and 7d price change"
        )
    if chg24 is not None and chg7 is not None:
        weighted = 0.4 * abs(chg24) + 0.6 * abs(chg7)
        detail = "24h %+.1f%%, 7d %+.1f%%" % (chg24, chg7)
    elif chg24 is not None:
        weighted = abs(chg24)
        detail = "24h %+.1f%% (7d unavailable)" % chg24
    else:
        weighted = abs(chg7)
        detail = "7d %+.1f%% (24h unavailable)" % chg7
    subscore = _clamp(1.0 - weighted / 40.0)
    return _component(
        "volatility", True, subscore, weighted, detail + " (volatility %.2f/1)" % subscore
    )


def _drawdown_component(values):
    ath_change = values["ath_change"]
    if ath_change is None:
        return _component(
            "ath_drawdown", False, None, None, "missing all-time-high change"
        )
    drawdown = abs(min(0.0, ath_change))
    subscore = _clamp(1.0 - drawdown / 95.0)
    if ath_change >= 0:
        reason = "at or above all-time high"
    else:
        reason = "%.1f%% below all-time high" % drawdown
    return _component("ath_drawdown", True, subscore, ath_change, reason)


def _holder_component(values):
    top10 = values["top10"]
    if top10 is None:
        return _component(
            "holder_concentration", False, None, None, "no holder distribution data"
        )
    top10 = max(0.0, min(100.0, top10))
    subscore = _clamp((90.0 - top10) / 70.0)
    count = values["holders_count"]
    count_text = "%s holders, " % _count(count) if count is not None else ""
    return _component(
        "holder_concentration",
        True,
        subscore,
        top10,
        "%stop 10 wallets hold %.1f%% (concentration %.2f/1)"
        % (count_text, top10, subscore),
    )


def _completeness_component(values):
    checks = [
        values["price"] is not None,
        values["market_cap"] is not None or values["fdv"] is not None,
        values["volume"] is not None,
        values["liquidity"] is not None,
        values["chg24"] is not None,
        values["chg7"] is not None,
        values["ath_change"] is not None,
        values["rank"] is not None,
        values["holders_count"] is not None,
        values["top10"] is not None,
    ]
    present = sum(1 for item in checks if item)
    subscore = present / float(len(checks))
    return _component(
        "data_completeness",
        True,
        subscore,
        present,
        "%d/%d expected fields present" % (present, len(checks)),
    )


def _money(value):
    if value is None:
        return "n/a"
    sign = "-" if value < 0 else ""
    value = abs(value)
    if value >= 1_000_000_000:
        return "%s$%.2fb" % (sign, value / 1_000_000_000)
    if value >= 1_000_000:
        return "%s$%.2fm" % (sign, value / 1_000_000)
    if value >= 1_000:
        return "%s$%.1fk" % (sign, value / 1_000)
    return "%s$%.2f" % (sign, value)


def _count(value):
    if value is None:
        return "n/a"
    if value >= 1_000_000:
        return "%.2fm" % (value / 1_000_000)
    if value >= 1_000:
        return "%.1fk" % (value / 1_000)
    return "%d" % value


def _flags(values, token):
    flags = []
    liquidity, volume = values["liquidity"], values["volume"]
    if liquidity is not None and liquidity <= 0:
        flags.append("no dex liquidity")
    elif liquidity is not None and liquidity < 10_000:
        flags.append("very low liquidity (<$10k)")
    if liquidity and volume is not None and liquidity > 0:
        turnover = volume / liquidity
        if turnover > 10:
            flags.append("possible wash trading (%.1fx volume/liquidity)" % turnover)
        elif turnover < 0.01:
            flags.append("dormant trading (<0.01x volume/liquidity)")
    if values["top10"] is not None and values["top10"] > 60:
        flags.append("concentrated holders (top 10 hold %.0f%%)" % values["top10"])
    if values["holders_count"] is not None and values["holders_count"] < 100:
        flags.append("fewer than 100 holders")

    info = token.get("info") if isinstance(token.get("info"), dict) else {}
    if str(info.get("mint_authority", "")).lower() == "yes":
        flags.append("active mint authority")
    if str(info.get("freeze_authority", "")).lower() == "yes":
        flags.append("active freeze authority")
    if str(info.get("is_honeypot", "")).lower() == "yes":
        flags.append("honeypot flagged")
    dev_pct = _num(info.get("developer_holding_pct"))
    if dev_pct is not None and dev_pct > 10:
        flags.append("developer holds %.1f%%" % dev_pct)
    return flags


def score_token(token):
    """Score one token dict and return score, band, components and reasons.

    ``token`` may be a collector snapshot row or any dict containing the raw
    CoinGecko market fields (``total_volume``, ``market_cap``, ...).  Missing
    values are handled component by component; this function never raises on
    absent fields.
    """
    if not isinstance(token, dict):
        token = {}
    values = _extract(token)
    components = {
        "liquidity_depth": _liquidity_component(values),
        "turnover_quality": _turnover_component(values),
        "market_cap_liquidity": _mcap_liquidity_component(values),
        "volatility": _volatility_component(values),
        "ath_drawdown": _drawdown_component(values),
        "holder_concentration": _holder_component(values),
        "data_completeness": _completeness_component(values),
    }

    available_weight = sum(
        c["weight"] for c in components.values() if c["available"]
    )
    earned = sum(c["points"] for c in components.values() if c["available"])
    if available_weight > 0:
        raw = 100.0 * earned / available_weight
    else:
        raw = 0.0
    coverage = available_weight / 100.0
    score = int(round(_clamp(raw * (0.60 + 0.40 * coverage), 0.0, 100.0)))

    if values["liquidity"] is None or coverage < 0.5:
        band = "unknown"
    elif score >= 70:
        band = "solid"
    elif score >= 45:
        band = "thin"
    else:
        band = "risky"

    reasons = [
        c["reason"] for c in components.values() if c["available"]
    ] + [
        "%s: %s" % (c["label"], c["reason"])
        for c in components.values()
        if not c["available"]
    ]
    flags = _flags(values, token)
    reasons.extend(flags)

    if band == "unknown":
        if values["liquidity"] is None:
            band_reason = "unknown: no onchain liquidity proxy for this token"
        else:
            band_reason = "unknown: only %.0f%% of score inputs available" % (
                coverage * 100
            )
    elif band == "solid":
        band_reason = "solid: several independent liquidity and holder signals agree"
    elif band == "thin":
        band_reason = "thin: real but shallow — treat size and exits with care"
    else:
        band_reason = "risky: weak or missing liquidity/survivability signals"
    reasons.insert(0, band_reason)

    return {
        "score": score,
        "band": band,
        "coverage": round(coverage, 4),
        "components": components,
        "reasons": reasons,
        "flags": flags,
        "band_reason": band_reason,
    }
