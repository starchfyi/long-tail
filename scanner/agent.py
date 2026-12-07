"""Tiny rule-based query engine over a long-tail snapshot.  No LLM calls.

``answer_query(snapshot, "show me the 5 highest scoring tokens")`` returns::

    {"answer": "...", "rows": [...], "intent": "top", "query": "..."}

The parser is intentionally tolerant: casing, ``$``, ``x`` suffixes, decimals
and the words above/below/over/under are all accepted.  Unknown queries fall
back to symbol/name search and then to a short help message.
"""

from __future__ import annotations

import re

from .score import score_token

BANDS = ("solid", "thin", "risky", "unknown")
BAND_HELP = "solid >= 70, thin >= 45, risky < 45, unknown = missing liquidity"


def _rows_from(snapshot):
    if isinstance(snapshot, dict):
        rows = snapshot.get("rows")
        if isinstance(rows, list):
            return rows
        return []
    if isinstance(snapshot, list):
        return snapshot
    return []


def _prepare(rows):
    prepared = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        if "score" not in row or "band" not in row:
            row = dict(row)
            row.update(score_token(row))
        prepared.append(row)
    return prepared


def _band(row):
    return str(row.get("band") or "unknown").lower()


def _score(row):
    try:
        return int(round(float(row.get("score") or 0)))
    except (TypeError, ValueError):
        return 0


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


def _symbol(row):
    return str(row.get("symbol") or row.get("id") or "?").lower()


def _label(row):
    return "%s (%d, %s)" % (_symbol(row), _score(row), _band(row))


def _fmt_money(value):
    if value is None:
        return "n/a"
    value = float(value)
    sign = "-" if value < 0 else ""
    value = abs(value)
    if value >= 1_000_000_000:
        return "%s$%.2fb" % (sign, value / 1_000_000_000)
    if value >= 1_000_000:
        return "%s$%.2fm" % (sign, value / 1_000_000)
    if value >= 1_000:
        return "%s$%.1fk" % (sign, value / 1_000)
    return "%s$%.2f" % (sign, value)


def _fmt_price(value):
    if value is None:
        return "n/a"
    value = float(value)
    if value >= 1:
        return "$%.2f" % value
    if value >= 0.01:
        return "$%.4f" % value
    text = ("$%.10f" % value).rstrip("0")
    return text if len(text) > 3 else "$%.10f" % value


def _fmt_pct(value):
    if value is None:
        return "n/a"
    return "%+.1f%%" % float(value)


def _parse_number(text):
    """Parse '3', '3.5x', '$0.01', '1.2m', '250k'."""
    if text is None:
        return None
    cleaned = str(text).strip().lower().replace(",", "").replace("$", "")
    match = re.match(r"^([0-9]*\.?[0-9]+)\s*([kmb])?", cleaned)
    if not match:
        return None
    try:
        number = float(match.group(1))
    except ValueError:
        return None
    multiplier = {"k": 1_000, "m": 1_000_000, "b": 1_000_000_000}.get(
        match.group(2) or "", 1
    )
    return number * multiplier


def _compare(value, operator, threshold):
    if value is None or threshold is None:
        return False
    operator = (operator or "above").lower()
    if operator in ("above", "over", "greater than", ">"):
        return value > threshold
    if operator in (">=", "at least", "min", "minimum"):
        return value >= threshold
    if operator in ("below", "under", "less than", "<"):
        return value < threshold
    if operator in ("at most", "<=", "max", "maximum"):
        return value <= threshold
    return value >= threshold


def _find_tokens(rows, text):
    """Resolve a symbol or name from free text.  Exact matches beat substrings."""
    needle = re.sub(r"\s+", " ", (text or "").strip().lower())
    needle = needle.strip(" $?.,'\"")
    if not needle:
        return []
    exact_symbol = [row for row in rows if _symbol(row) == needle]
    if exact_symbol:
        return exact_symbol
    exact_name = [
        row for row in rows if str(row.get("name") or "").lower() == needle
    ]
    if exact_name:
        return exact_name
    # "the bonk token" -> try individual words against symbols.
    words = re.findall(r"[a-z0-9._-]{2,}", needle)
    for word in words:
        matches = [row for row in rows if _symbol(row) == word]
        if matches:
            return matches
    name_matches = [
        row for row in rows if needle and needle in str(row.get("name") or "").lower()
    ]
    if len(name_matches) == 1:
        return name_matches
    return []


def _filter(rows, predicate):
    return [row for row in rows if predicate(row)]


def _turnover(row):
    value = _num(row.get("vol_liq_ratio"))
    if value is not None:
        return value
    volume = _num(row.get("turnover_volume_usd"))
    if volume is None:
        volume = _num(row.get("volume_24h"))
    liquidity = _num(row.get("liquidity_usd"))
    if volume is not None and liquidity not in (None, 0):
        return volume / liquidity
    return None


def _summary_line(row):
    parts = []
    liquidity = _num(row.get("liquidity_usd"))
    turnover = _turnover(row)
    top10 = _num(row.get("top10_holder_pct"))
    flags = row.get("flags") or []
    if liquidity is not None:
        parts.append("liquidity %s" % _fmt_money(liquidity))
    if turnover is not None:
        parts.append("%.2fx turnover" % turnover)
    if top10 is not None:
        parts.append("top-10 holders %.1f%%" % top10)
    if flags:
        parts.append("flags: " + ", ".join(str(flag) for flag in flags[:3]))
    return "; ".join(parts)


def _band_counts(rows):
    counts = {band: 0 for band in BANDS}
    for row in rows:
        band = _band(row)
        counts[band] = counts.get(band, 0) + 1
    return counts


def _list_labels(rows, limit=8):
    labels = [_label(row) for row in rows[:limit]]
    if len(rows) > limit:
        labels.append("+%d more" % (len(rows) - limit))
    return ", ".join(labels)


def _result(intent, answer, rows, query):
    return {
        "answer": answer,
        "rows": rows,
        "intent": intent,
        "query": query,
    }


def answer_query(snapshot, query):
    """Answer one natural-language query against a snapshot dict."""
    rows = _prepare(_rows_from(snapshot))
    original = (query or "").strip()
    q = re.sub(r"\s+", " ", original.lower().replace("\u2019", "'"))
    if not q:
        return _result(
            "help",
            "ask me about the snapshot: top tokens, turnover, price, score, "
            "bands, or a symbol. examples: \"top 5\", \"volume/liquidity above 3\", "
            "\"is bonk real\".",
            [],
            original,
        )

    if not rows:
        return _result(
            "empty",
            "this snapshot has no rows — run `make scan` to populate it.",
            [],
            original,
        )

    # ---- counts by band -------------------------------------------------
    if re.search(r"\b(?:how many|count|number of)\b", q):
        band_match = re.search(r"\b(solid|thin|risky|unknown)\b", q)
        if band_match:
            band = band_match.group(1)
            matches = _filter(rows, lambda row: _band(row) == band)
            counts = _band_counts(rows)
            answer = "%d of %d tokens are in the %s band (%s)." % (
                len(matches),
                len(rows),
                band,
                BAND_HELP,
            )
            if matches:
                answer += " " + _list_labels(matches, 6) + "."
            else:
                answer += " no tokens in this snapshot match."
            answer += " solid %d / thin %d / risky %d / unknown %d." % (
                counts["solid"],
                counts["thin"],
                counts["risky"],
                counts["unknown"],
            )
            return _result("band_count", answer, matches, original)
        if "token" in q:
            counts = _band_counts(rows)
            answer = "%d tokens: solid %d, thin %d, risky %d, unknown %d." % (
                len(rows),
                counts["solid"],
                counts["thin"],
                counts["risky"],
                counts["unknown"],
            )
            return _result("count", answer, rows, original)

    # ---- score threshold ------------------------------------------------
    match = re.search(
        r"(?:min(?:imum)?\s+)?score\s*(?:is\s*)?"
        r"(above|over|greater than|>=|>|at least|below|under|less than|<=|<)\s*(\d+)",
        q,
    )
    if not match:
        match = re.search(
            r"(?:min(?:imum)?\s+score|score\s+of\s+at\s+least)\s*(\d+)", q
        )
        if match:
            threshold = float(match.group(1))
            matches = _filter(rows, lambda row: _score(row) >= threshold)
            answer = "%d tokens score at least %d." % (len(matches), threshold)
            if matches:
                answer += " " + _list_labels(matches, 8) + "."
            return _result("score_threshold", answer, matches, original)
    else:
        operator, number = match.group(1), float(match.group(2))
        matches = _filter(rows, lambda row: _compare(_score(row), operator, number))
        matches.sort(key=lambda row: _score(row), reverse=True)
        answer = "%d tokens have a score %s %d." % (len(matches), operator, number)
        if matches:
            answer += " " + _list_labels(matches) + "."
        return _result("score_threshold", answer, matches, original)

    # ---- score / verdict for one symbol ---------------------------------
    match = re.search(r"score\s+(?:of|for)\s+\$?([a-z0-9._-]+)", q)
    if not match:
        match = re.search(r"what(?:'s| is) the score (?:of|for)\s+\$?([a-z0-9._-]+)", q)
    if not match:
        match = re.search(r"what score does\s+\$?([a-z0-9._-]+)\s+have", q)
    if match:
        matches = _find_tokens(rows, match.group(1))
        return _score_answer(matches, original, match.group(1))

    # ---- is it real? ----------------------------------------------------
    match = re.search(
        r"^(?:is|are)\s+(.+?)\s+(?:real|legit|legitimate|safe|a scam|trustworthy)\??$",
        q,
    )
    if match:
        needle = match.group(1)
        matches = _find_tokens(rows, needle)
        return _real_answer(matches, original, needle)

    # ---- why? -----------------------------------------------------------
    if q.startswith(("why ", "explain ")):
        needle = re.sub(r"^(?:why|explain)\s+(?:is\s+|does\s+)?", "", q)
        needle = re.sub(r"\s+(?:risky|thin|solid|unknown|scored?|score|so\s+\w+)\b.*$", "", needle)
        matches = _find_tokens(rows, needle)
        if matches:
            row = matches[0]
            reasons = list(row.get("reasons") or [])
            flags = list(row.get("flags") or [])
            if flags:
                reasons.append("flags: " + ", ".join(str(flag) for flag in flags))
            answer = "%s scores %d (%s). why: %s" % (
                _symbol(row),
                _score(row),
                _band(row),
                "; ".join(str(reason) for reason in reasons) or "no reasons recorded",
            )
            return _result("explain", answer, matches, original)

    # ---- turnover / volume-liquidity ratio ------------------------------
    match = re.search(
        r"(?:volume\s*/\s*liquidity|vol\s*/\s*liq|v\s*/\s*l|turnover)"
        r"(?:\s+ratio)?\s*"
        r"(above|over|greater than|>=|>|at least|below|under|less than|<=|<)?\s*"
        r"\$?([0-9]*\.?[0-9]+)\s*[x%]?",
        q,
    )
    if match:
        operator = match.group(1) or "above"
        number = float(match.group(2))
        matches = _filter(rows, lambda row: _compare(_turnover(row), operator, number))
        matches.sort(key=lambda row: _turnover(row) or 0, reverse=True)
        answer = "%d tokens have volume/liquidity %s %.2fx." % (
            len(matches),
            operator,
            number,
        )
        if matches:
            answer += " " + _list_labels(matches) + "."
            if number >= 10 and operator in ("above", "over", ">", ">=", "at least"):
                answer += " turnover above 10x is flagged as possible wash trading."
        return _result("turnover", answer, matches, original)

    if re.search(r"\b(?:highest|most)\s+(?:turnover|volume/liquidity|vol/liq)", q):
        matches = [row for row in rows if _turnover(row) is not None]
        matches.sort(key=lambda row: _turnover(row) or 0, reverse=True)
        matches = matches[:10]
        return _result(
            "turnover_top",
            "highest volume/liquidity: " + (_list_labels(matches) or "no data") + ".",
            matches,
            original,
        )

    # ---- price filters --------------------------------------------------
    match = re.search(
        r"(?:priced?|price|trading|costs?)\s*(?:is\s*)?"
        r"(under|below|less than|<=|<|over|above|greater than|>=|>)\s*"
        r"\$?([0-9.,]+)\s*([kmb])?",
        q,
    )
    if not match and not re.search(
        r"\b(?:liquidity|market\s*cap|mcap|score|turnover|volume)\b", q
    ):
        # bare "under $0.01" is still a price question, unless another
        # metric (liquidity, market cap, ...) owns the comparison
        match = re.search(
            r"\b(under|below|less than)\s+\$([0-9.,]+)\s*([kmb])?", q
        )
    if match:
        operator = match.group(1)
        number = _parse_number(
            match.group(2) + (match.group(3) or "")
        )
        matches = []
        for row in rows:
            price = _num(row.get("price_usd"))
            if price is not None and _compare(price, operator, number):
                matches.append(row)
        matches.sort(key=lambda row: _num(row.get("price_usd")) or 0)
        answer = "%d tokens are priced %s %s." % (
            len(matches),
            operator,
            _fmt_price(number),
        )
        if matches:
            answer += " " + _list_labels(matches) + "."
        return _result("price", answer, matches, original)

    # ---- liquidity filters ---------------------------------------------
    match = re.search(
        r"(?:onchain\s+|dex\s+)?liquidity\s*"
        r"(above|over|greater than|>=|>|at least|below|under|less than|<=|<)\s*"
        r"\$?([0-9.,]+)\s*([kmb])?",
        q,
    )
    if match:
        operator = match.group(1)
        number = _parse_number(match.group(2) + (match.group(3) or ""))
        matches = _filter(
            rows, lambda row: _compare(_num(row.get("liquidity_usd")), operator, number)
        )
        matches.sort(key=lambda row: _num(row.get("liquidity_usd")) or 0, reverse=True)
        answer = "%d tokens have liquidity %s %s." % (
            len(matches),
            operator,
            _fmt_money(number),
        )
        if matches:
            answer += " " + _list_labels(matches) + "."
        return _result("liquidity", answer, matches, original)

    # ---- market-cap filters ---------------------------------------------
    match = re.search(
        r"(?:market\s*cap|mcap|capitalization)\s*"
        r"(above|over|greater than|>=|>|at least|below|under|less than|<=|<)\s*"
        r"\$?([0-9.,]+)\s*([kmb])?",
        q,
    )
    if match:
        operator = match.group(1)
        number = _parse_number(match.group(2) + (match.group(3) or ""))
        matches = _filter(
            rows, lambda row: _compare(_num(row.get("market_cap")), operator, number)
        )
        matches.sort(key=lambda row: _num(row.get("market_cap")) or 0, reverse=True)
        answer = "%d tokens have market cap %s %s." % (
            len(matches),
            operator,
            _fmt_money(number),
        )
        if matches:
            answer += " " + _list_labels(matches) + "."
        return _result("market_cap", answer, matches, original)

    # ---- band listing ---------------------------------------------------
    match = re.search(r"\b(solid|thin|risky|unknown)\b", q)
    if match and re.search(
        r"\b(?:show|which|list|find|give|tokens?|ones?|band)\b", q
    ):
        band = match.group(1)
        matches = _filter(rows, lambda row: _band(row) == band)
        matches.sort(key=lambda row: _score(row), reverse=True)
        answer = "%d tokens are in the %s band. %s" % (
            len(matches),
            band,
            _list_labels(matches) if matches else "none.",
        )
        return _result("band", answer, matches, original)

    # ---- top / highest scoring -----------------------------------------
    top_match = re.search(r"\btop\s+(\d+)\b", q)
    if not top_match:
        top_match = re.search(r"\b(\d+)\s+(?:highest|best|top)", q)
    wants_top = bool(
        top_match
        or re.search(r"\b(?:top|best|highest)[- ]?scor", q)
        or re.search(r"\btop\s+tokens?\b", q)
    )
    if wants_top:
        count = int(top_match.group(1)) if top_match else 10
        count = max(1, min(100, count))
        matches = sorted(rows, key=lambda row: (_score(row), _band(row) != "unknown"), reverse=True)
        matches = matches[:count]
        answer = "top %d highest-scoring tokens: %s." % (
            len(matches),
            _list_labels(matches, count),
        )
        if any(_band(row) == "unknown" for row in matches):
            answer += " (unknown-band rows have missing liquidity data.)"
        return _result("top", answer, matches, original)

    if re.search(r"\b(?:lowest|worst)[- ]?scor", q):
        count = 10
        num_match = re.search(r"\b(\d+)\s+(?:lowest|worst)", q)
        if num_match:
            count = max(1, min(100, int(num_match.group(1))))
        matches = sorted(rows, key=lambda row: _score(row))[:count]
        return _result(
            "bottom",
            "lowest-scoring tokens: " + _list_labels(matches) + ".",
            matches,
            original,
        )

    # ---- direct symbol/name search -------------------------------------
    cleaned = re.sub(
        r"^(?:show|find|search|lookup|look up|tell me about|what about|"
        r"what is|what's|info on|get)\s+(?:me\s+)?(?:the\s+)?",
        "",
        q,
    )
    cleaned = re.sub(r"\s+(?:token|coin|score|info)\??$", "", cleaned)
    matches = _find_tokens(rows, cleaned)
    if not matches:
        matches = _find_tokens(rows, q)
    if matches:
        return _score_answer(matches, original, cleaned or q)

    return _result(
        "help",
        "i didn't catch that. try: \"top 5\", \"highest scoring\", "
        "\"volume/liquidity above 3\", \"tokens priced under $0.01\", "
        "\"how many risky tokens are there\", \"score of bonk\", "
        "\"is bonk real\", or a symbol.",
        [],
        original,
    )


def _score_answer(matches, original, needle):
    if not matches:
        return _result(
            "not_found",
            "no token matching %r in this snapshot." % needle,
            [],
            original,
        )
    if len(matches) > 1:
        matches = sorted(matches, key=lambda row: _score(row), reverse=True)
        answer = "%d tokens match %r (symbols can collide): %s." % (
            len(matches),
            needle,
            _list_labels(matches),
        )
        return _result("score", answer, matches, original)
    row = matches[0]
    summary = _summary_line(row)
    band_reason = str(row.get("band_reason") or "").strip()
    if band_reason and not band_reason.endswith((".", "!", "?")):
        band_reason += "."
    answer = "%s scores %d/100 (%s). %s" % (
        _symbol(row),
        _score(row),
        _band(row),
        band_reason,
    )
    if summary:
        answer += " " + summary + "."
    return _result("score", answer, matches, original)


def _real_answer(matches, original, needle):
    if not matches:
        return _result(
            "not_found",
            "no token matching %r in this snapshot." % needle,
            [],
            original,
        )
    if len(matches) > 1:
        matches = sorted(matches, key=lambda row: _score(row), reverse=True)
        answer = "%d tokens match %r. scores: %s." % (
            len(matches),
            needle,
            _list_labels(matches),
        )
        return _result("real", answer, matches, original)
    row = matches[0]
    band = _band(row)
    summary = _summary_line(row)
    if band == "solid":
        verdict = "looks real by these signals"
    elif band == "thin":
        verdict = "is real but thin — the market is shallow"
    elif band == "risky":
        verdict = "shows high risk signals"
    else:
        verdict = "cannot be verified: not enough liquidity data"
    answer = "%s %s: score %d/100 (%s)." % (
        _symbol(row),
        verdict,
        _score(row),
        band,
    )
    if summary:
        answer += " " + summary + "."
    reasons = row.get("reasons") or []
    if reasons:
        answer += " why: " + "; ".join(str(reason) for reason in reasons[:4]) + "."
    return _result("real", answer, matches, original)


# Friendly alias for callers that prefer a shorter name.
answer = answer_query
