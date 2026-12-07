"""Small, dependency-free CoinGecko client for long-tail.

Two API surfaces are supported:

* CoinGecko Pro / Analyst (``pro-api.coingecko.com``), used automatically when
  a key is available.  The key is read from ``COINGECKO_KEY`` first and then
  from ``~/.starch-accounts/coingecko`` (one line).  It is only ever placed in
  an HTTP header -- never in a URL, cache file, snapshot or log line.
* The public API (``api.coingecko.com``), used when no key is configured or
  when a configured Pro key is rejected.  The repo therefore runs unchanged
  for anyone without a key.

Every network request goes through a shared rate limiter, retries 429/5xx and
transient network errors with exponential backoff and jitter, and is cached on
disk.  Cache entries do not contain credentials.

Public helpers required by the rest of the project:

    fetch_markets(pages=2, per_page=250)
    fetch_onchain_token(address)

Additional helpers used by the scanner for richer enrichment:

    fetch_coin_list()
    solana_address_map()
    fetch_onchain_tokens(addresses)
    fetch_onchain_token_info(address)
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

API_PUBLIC = "https://api.coingecko.com/api/v3"
API_PRO = "https://pro-api.coingecko.com/api/v3"
DEFAULT_KEY_FILE = os.path.expanduser("~/.starch-accounts/coingecko")
DEFAULT_CACHE_DIR = os.path.join("data", "cache")
USER_AGENT = "long-tail/1.0 (solana token intelligence; hackathon project)"

# Public CoinGecko is aggressively limited.  Stay well under ~25/min.
PUBLIC_MAX_PER_MINUTE = 20
# Analyst plan allows 500 calls/min; we use a fraction of that to be polite.
PRO_MAX_PER_MINUTE = 180

CATEGORY = "solana-ecosystem"


class ApiError(Exception):
    """A non-retryable (or retry-exhausted) API failure."""

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def load_api_key():
    """Return the CoinGecko key from the environment or the key file.

    The value is never logged or stored anywhere by this module.
    """
    key = os.environ.get("COINGECKO_KEY", "").strip()
    if key:
        return key
    try:
        with open(DEFAULT_KEY_FILE, "r", encoding="utf-8") as handle:
            key = handle.readline().strip()
    except OSError:
        return None
    return key or None


def _iso_now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _as_float(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number


class RateLimiter:
    """Simple spacing-based limiter shared by every request in a process."""

    def __init__(self, max_per_minute=25):
        self.max_per_minute = max(1, int(max_per_minute))
        self.min_interval = 60.0 / self.max_per_minute
        self._last = 0.0

    def wait(self):
        now = time.monotonic()
        delay = (self._last + self.min_interval) - now
        # Jitter keeps concurrent scripts from synchronising their bursts.
        delay += random.uniform(0.0, min(0.35, self.min_interval * 0.2))
        if delay > 0:
            time.sleep(delay)
        self._last = time.monotonic()


class CoinGeckoClient:
    """Rate-limited, cached, retrying client for the CoinGecko v3 API."""

    def __init__(
        self,
        api_key=None,
        cache_dir=DEFAULT_CACHE_DIR,
        cache_ttl=3600,
        max_per_minute=None,
        timeout=30.0,
        max_retries=4,
        verbose=True,
    ):
        if api_key is None:
            api_key = load_api_key()
        self.api_key = (api_key or "").strip() or None
        self.use_pro = bool(self.api_key)
        self.base_url = API_PRO if self.use_pro else API_PUBLIC
        self.cache_dir = cache_dir
        self.cache_ttl = int(cache_ttl)
        self.timeout = float(timeout)
        self.max_retries = max(0, int(max_retries))
        self.verbose = verbose
        if max_per_minute is None:
            max_per_minute = PRO_MAX_PER_MINUTE if self.use_pro else PUBLIC_MAX_PER_MINUTE
        self.limiter = RateLimiter(max_per_minute)
        self.notes = []
        self.request_count = 0

    # ------------------------------------------------------------------ http
    @property
    def auth_mode(self):
        return "pro" if self.use_pro else "public"

    def _headers(self):
        headers = {
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        }
        if self.use_pro and self.api_key:
            headers["x-cg-pro-api-key"] = self.api_key
        return headers

    def _log(self, message):
        if self.verbose:
            print("[coingecko] " + message, file=sys.stderr)

    def _downgrade_to_public(self, reason):
        if not self.use_pro:
            return False
        self._log("pro key rejected (%s); falling back to public API" % reason)
        self.notes.append("pro key rejected (%s); fell back to public API" % reason)
        self.use_pro = False
        self.base_url = API_PUBLIC
        self.limiter = RateLimiter(PUBLIC_MAX_PER_MINUTE)
        return True

    def _request_json(self, url):
        """GET *url* with retry/backoff.  The key (if any) is a header only."""
        self.request_count += 1
        headers = self._headers()
        last_error = None
        for attempt in range(self.max_retries + 1):
            self.limiter.wait()
            request = urllib.request.Request(url, headers=headers)
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    raw = response.read()
                return json.loads(raw.decode("utf-8"))
            except urllib.error.HTTPError as exc:
                status = exc.code
                if status in (401, 403) and self._downgrade_to_public(status):
                    headers = self._headers()
                    url = url.replace(API_PRO, API_PUBLIC, 1)
                    continue
                last_error = ApiError("HTTP %s for %s" % (status, url), status)
                if status == 404:
                    raise last_error
                if status == 429:
                    retry_after = exc.headers.get("Retry-After") if exc.headers else None
                    try:
                        delay = float(retry_after) if retry_after else 5.0 * (2**attempt)
                    except (TypeError, ValueError):
                        delay = 5.0 * (2**attempt)
                    delay = min(60.0, delay) + random.uniform(0.0, 1.0)
                    self._log("rate limited; sleeping %.1fs" % delay)
                elif 500 <= status < 600:
                    delay = min(45.0, 2.0 * (2**attempt)) + random.uniform(0.0, 1.0)
                    self._log("server error %s; retrying in %.1fs" % (status, delay))
                else:
                    raise last_error
                if attempt == self.max_retries:
                    break
                time.sleep(delay)
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                last_error = ApiError("network error for %s: %s" % (url, exc))
                delay = min(30.0, 2.0 * (2**attempt)) + random.uniform(0.0, 1.0)
                self._log("network error (%s); retrying in %.1fs" % (exc, delay))
                if attempt == self.max_retries:
                    break
                time.sleep(delay)
            except json.JSONDecodeError as exc:
                last_error = ApiError("invalid JSON from %s: %s" % (url, exc))
                if attempt == self.max_retries:
                    break
                time.sleep(2.0 * (2**attempt))
        raise last_error or ApiError("request failed for %s" % url)

    # ----------------------------------------------------------------- cache
    def _cache_path(self, url):
        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:32]
        return os.path.join(self.cache_dir, "cg-%s.json" % digest)

    def _read_cache(self, url, ttl):
        if ttl is None:
            ttl = self.cache_ttl
        if ttl <= 0:
            return None
        path = self._cache_path(url)
        try:
            with open(path, "r", encoding="utf-8") as handle:
                payload = json.load(handle)
        except (OSError, ValueError):
            return None
        fetched_at = payload.get("fetched_at")
        if not isinstance(fetched_at, (int, float)):
            return None
        if time.time() - fetched_at > ttl:
            return None
        if payload.get("url") != url:
            return None
        return payload.get("data")

    def _write_cache(self, url, data):
        path = self._cache_path(url)
        try:
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            payload = {
                "url": url,
                "fetched_at": time.time(),
                "fetched_at_iso": _iso_now(),
                "data": data,
            }
            tmp = "%s.%d.tmp" % (path, os.getpid())
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, separators=(",", ":"))
            os.replace(tmp, path)
        except OSError as exc:
            self._log("could not write cache: %s" % exc)

    def get(self, path, params=None, cache_ttl=None):
        """GET a v3 path, using the on-disk cache when it is fresh."""
        query = urllib.parse.urlencode(params or {}, doseq=True)
        url = self.base_url + path + (("?" + query) if query else "")
        cached = self._read_cache(url, cache_ttl)
        if cached is not None:
            return cached
        data = self._request_json(url)
        self._write_cache(url, data)
        return data

    # --------------------------------------------------------------- markets
    def fetch_markets(self, pages=2, per_page=250, cache_ttl=None):
        """Fetch ``solana-ecosystem`` markets across *pages*.

        Returns a dict with ``tokens`` (de-duplicated by CoinGecko id), page
        statistics and a list of non-fatal errors.  A failed page is skipped;
        one bad call never aborts a scan.
        """
        pages = max(1, int(pages))
        per_page = max(1, min(250, int(per_page)))
        tokens = []
        seen = set()
        errors = []
        succeeded = 0

        for page in range(1, pages + 1):
            params = {
                "vs_currency": "usd",
                "category": CATEGORY,
                "order": "market_cap_desc",
                "per_page": per_page,
                "page": page,
                "sparkline": "false",
                "price_change_percentage": "24h,7d",
                "locale": "en",
            }
            try:
                data = self.get("/coins/markets", params, cache_ttl=cache_ttl)
            except ApiError as exc:
                errors.append("page %d: %s" % (page, exc))
                continue
            if not isinstance(data, list):
                errors.append("page %d: unexpected response shape" % page)
                continue
            succeeded += 1
            for token in data:
                if not isinstance(token, dict):
                    continue
                token_id = token.get("id")
                if not token_id or token_id in seen:
                    continue
                seen.add(token_id)
                tokens.append(token)
            self._log("markets page %d/%d: %d tokens" % (page, pages, len(data)))

        if not tokens:
            self.notes.append("no market pages succeeded")
        return {
            "tokens": tokens,
            "pages_requested": pages,
            "pages_succeeded": succeeded,
            "errors": errors,
        }

    def fetch_coin_list(self, cache_ttl=86400):
        """Return CoinGecko's full coin list (with platforms) or ``[]``."""
        try:
            data = self.get(
                "/coins/list", {"include_platform": "true"}, cache_ttl=cache_ttl
            )
        except ApiError as exc:
            self.notes.append("coin list unavailable: %s" % exc)
            return []
        return data if isinstance(data, list) else []

    def solana_address_map(self, cache_ttl=86400):
        """Map CoinGecko coin id -> Solana mint address."""
        mapping = {}
        for entry in self.fetch_coin_list(cache_ttl=cache_ttl):
            if not isinstance(entry, dict):
                continue
            coin_id = entry.get("id")
            platforms = entry.get("platforms") or {}
            address = platforms.get("solana") if isinstance(platforms, dict) else None
            if coin_id and address:
                mapping[coin_id] = address
        return mapping

    # --------------------------------------------------------------- onchain
    def fetch_onchain_token(self, address, cache_ttl=None):
        """Fetch liquidity/FDV/volume for one Solana mint.

        Returns the ``data.attributes`` dict, or ``None`` when the token is not
        covered by the onchain API.  Never raises for a single bad token.
        """
        try:
            data = self.get(
                "/onchain/networks/solana/tokens/%s" % urllib.parse.quote(address),
                cache_ttl=cache_ttl,
            )
        except ApiError as exc:
            if exc.status != 404:
                self._log("onchain token %s failed: %s" % (address, exc))
            return None
        if not isinstance(data, dict):
            return None
        attributes = (data.get("data") or {}).get("attributes")
        return attributes if isinstance(attributes, dict) else None

    def fetch_onchain_tokens(self, addresses, cache_ttl=None, batch_size=30):
        """Batch liquidity data via ``/tokens/multi/{addresses}``.

        Returns ``(mapping, errors)`` where mapping is address -> attributes.
        Addresses are matched case-sensitively (Solana mints are base58).
        Falls back to individual calls if a batch request fails.
        """
        unique = []
        seen = set()
        for address in addresses or []:
            if address and address not in seen:
                seen.add(address)
                unique.append(address)

        result = {}
        errors = []
        for start in range(0, len(unique), max(1, batch_size)):
            chunk = unique[start : start + batch_size]
            path = "/onchain/networks/solana/tokens/multi/" + ",".join(
                urllib.parse.quote(address) for address in chunk
            )
            try:
                data = self.get(path, cache_ttl=cache_ttl)
                entries = (data or {}).get("data") if isinstance(data, dict) else None
                if not isinstance(entries, list):
                    raise ApiError("unexpected multi-token response")
                for entry in entries:
                    attributes = (entry or {}).get("attributes") or {}
                    address = attributes.get("address")
                    if address:
                        result[address] = attributes
            except ApiError as exc:
                errors.append("batch %d: %s" % (start // max(1, batch_size) + 1, exc))
                for address in chunk:
                    attributes = self.fetch_onchain_token(address, cache_ttl=cache_ttl)
                    if attributes:
                        result[address] = attributes
        return result, errors

    def fetch_onchain_token_info(self, address, cache_ttl=None):
        """Fetch holder/authority/social metadata for one Solana mint."""
        try:
            data = self.get(
                "/onchain/networks/solana/tokens/%s/info" % urllib.parse.quote(address),
                cache_ttl=cache_ttl,
            )
        except ApiError as exc:
            if exc.status != 404:
                self._log("onchain info %s failed: %s" % (address, exc))
            return None
        if not isinstance(data, dict):
            return None
        attributes = (data.get("data") or {}).get("attributes")
        return attributes if isinstance(attributes, dict) else None


# ------------------------------------------------------------------ module API
_default_client = None


def default_client():
    global _default_client
    if _default_client is None:
        _default_client = CoinGeckoClient()
    return _default_client


def fetch_markets(pages=2, per_page=250):
    """Module-level convenience wrapper around :meth:`fetch_markets`."""
    return default_client().fetch_markets(pages=pages, per_page=per_page)


def fetch_onchain_token(address):
    """Module-level convenience wrapper around :meth:`fetch_onchain_token`."""
    return default_client().fetch_onchain_token(address)


if __name__ == "__main__":  # pragma: no cover - tiny debugging entry point
    import argparse

    parser = argparse.ArgumentParser(description="Probe the CoinGecko client")
    parser.add_argument("--ping", action="store_true")
    parser.add_argument("--markets", type=int, default=0)
    parser.add_argument("--token")
    args = parser.parse_args()
    client = CoinGeckoClient()
    print("auth_mode:", client.auth_mode)
    if args.markets:
        result = client.fetch_markets(pages=1, per_page=args.markets)
        print("tokens:", len(result["tokens"]), "errors:", result["errors"])
    if args.token:
        print(json.dumps(client.fetch_onchain_token(args.token), indent=2)[:2000])
        print(json.dumps(client.fetch_onchain_token_info(args.token), indent=2)[:2000])
    if args.ping:
        print(client.get("/ping", cache_ttl=0))
