'use strict';

/* long-tail dashboard.  Dependency-free vanilla JS.
 *
 * Loads ../data/snapshot.json (same origin) and falls back to a small inline
 * sample when the scanner has not been run.  The chat box is a JS port of the
 * same rule-based agent in scanner/agent.py.  No network calls except the
 * snapshot fetch, and no API key ever reaches this file.
 */

const SNAPSHOT_URL = '../data/snapshot.json';
/* try the repo-root layout first, then a self-contained deploy layout
   where index.html, app.js and data/ all sit in the same directory. */
const SNAPSHOT_URLS = [SNAPSHOT_URL, 'data/snapshot.json'];
const BANDS = ['solid', 'thin', 'risky', 'unknown'];

const SAMPLE_SNAPSHOT = {
  generated_at: null,
  sample: true,
  summary: {
    tokens: 6,
    scored: 5,
    bands: { solid: 2, thin: 2, risky: 1, unknown: 1 },
    median_score: 60,
    total_liquidity_usd: 5140000,
    total_volume_24h_usd: 11500000,
    with_liquidity: 5,
    with_holder_data: 5
  },
  rows: [
    {
      id: 'bonk', symbol: 'bonk', name: 'Bonk', address: 'DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263',
      price_usd: 0.000018, market_cap: 1200000000, market_cap_rank: 118, volume_24h: 1800000,
      turnover_volume_usd: 1800000, liquidity_usd: 2400000, vol_liq_ratio: 0.75,
      top10_holder_pct: 30.0, holders_count: 900000, price_change_24h: 2.1, price_change_7d: 4.2,
      ath_change_percentage: -40, score: 74, band: 'solid',
      band_reason: 'solid: several independent liquidity and holder signals agree',
      reasons: ['solid: several independent liquidity and holder signals agree', 'onchain liquidity $2.40m', 'top 10 wallets hold 30.0%'],
      flags: []
    },
    {
      id: 'spx', symbol: 'spx', name: 'SPX6900', address: 'J3NKxxXZcnNiMjKw9hYb2K4LUxgwB6t1FtPtQVsv3KFr',
      price_usd: 0.42, market_cap: 380000000, market_cap_rank: 129, volume_24h: 3200000,
      turnover_volume_usd: 600000, liquidity_usd: 2100000, vol_liq_ratio: 0.29,
      top10_holder_pct: 16.8, holders_count: 78000, price_change_24h: -3.4, price_change_7d: 8.0,
      ath_change_percentage: -55, score: 71, band: 'solid',
      band_reason: 'solid: several independent liquidity and holder signals agree',
      reasons: ['solid: several independent liquidity and holder signals agree', 'onchain liquidity $2.10m'],
      flags: []
    },
    {
      id: 'dogwifcoin', symbol: 'wif', name: 'dogwifhat', address: 'EKpQGSJtjMFqKZ9KQanSqYXRcF8fBopzLHYxdM65zcjm',
      price_usd: 0.0021, market_cap: 210000000, market_cap_rank: 132, volume_24h: 4000000,
      turnover_volume_usd: 4000000, liquidity_usd: 1000000, vol_liq_ratio: 4.0,
      top10_holder_pct: 45.0, holders_count: 200000, price_change_24h: -8.0, price_change_7d: 12.0,
      ath_change_percentage: -70, score: 61, band: 'thin',
      band_reason: 'thin: real but shallow — treat size and exits with care',
      reasons: ['thin: real but shallow', '4.00x 24h volume/liquidity'],
      flags: []
    },
    {
      id: 'popcat', symbol: 'popcat', name: 'Popcat', address: '7GCihgDB8fe6KNjn2MYtkzZcRjQy3t9GHdC8uHYmW2hr',
      price_usd: 0.48, market_cap: 470000000, market_cap_rank: 111, volume_24h: 2000000,
      turnover_volume_usd: 2000000, liquidity_usd: 2000000, vol_liq_ratio: 1.0,
      top10_holder_pct: 50.0, holders_count: 80000, price_change_24h: 5.0, price_change_7d: -10.0,
      ath_change_percentage: -55, score: 52, band: 'thin',
      band_reason: 'thin: real but shallow — treat size and exits with care',
      reasons: ['thin: real but shallow', 'concentrated holders'],
      flags: []
    },
    {
      id: 'ruggy', symbol: 'ruggy', name: 'Ruggy Token', address: 'RUGGY111111111111111111111111111111111111111',
      price_usd: 0.000001, market_cap: 1000000, market_cap_rank: 1500, volume_24h: 500000,
      turnover_volume_usd: 500000, liquidity_usd: 10000, vol_liq_ratio: 50.0,
      top10_holder_pct: 85.0, holders_count: 60, price_change_24h: -60, price_change_7d: -80,
      ath_change_percentage: -99, score: 22, band: 'risky',
      band_reason: 'risky: weak or missing liquidity/survivability signals',
      reasons: ['risky: weak signals', 'possible wash trading (50.0x volume/liquidity)'],
      flags: ['possible wash trading (50.0x volume/liquidity)', 'concentrated holders (top 10 hold 85%)']
    },
    {
      id: 'mystery', symbol: 'mystery', name: 'Mystery Coin', address: 'MYS1111111111111111111111111111111111111111',
      price_usd: 0.1, market_cap: 10000000, market_cap_rank: 800, volume_24h: 100000,
      turnover_volume_usd: null, liquidity_usd: null, vol_liq_ratio: null,
      top10_holder_pct: null, holders_count: null, price_change_24h: 10, price_change_7d: 10,
      ath_change_percentage: -20, score: 55, band: 'unknown',
      band_reason: 'unknown: no onchain liquidity proxy for this token',
      reasons: ['unknown: no onchain liquidity proxy for this token'],
      flags: []
    }
  ]
};

const state = {
  snapshot: null,
  rows: [],
  live: false,
  sort: { key: 'score', dir: -1 },
  filters: { minScore: 0, band: 'all', q: '' }
};

const $ = (id) => document.getElementById(id);

/* ------------------------------------------------------------------ boot */
async function boot() {
  let lastError = null;
  for (const url of SNAPSHOT_URLS) {
    try {
      const response = await fetch(url, { cache: 'no-store' });
      if (!response.ok) throw new Error('http ' + response.status);
      const data = await response.json();
      if (!data || !Array.isArray(data.rows)) throw new Error('snapshot has no rows array');
      state.snapshot = data;
      state.rows = normalizeRows(data.rows);
      state.live = true;
      lastError = null;
      break;
    } catch (error) {
      lastError = error;
    }
  }
  if (!state.live) {
    state.snapshot = SAMPLE_SNAPSHOT;
    state.rows = normalizeRows(SAMPLE_SNAPSHOT.rows);
    showNotice(lastError && lastError.message ? lastError.message : 'fetch failed');
  }

  wireControls();
  renderSource();
  renderStats();
  renderSignals();
  renderTable();
}

function normalizeRows(rows) {
  return rows
    .filter((row) => row && typeof row === 'object')
    .map((row) => {
      const band = String(row.band || 'unknown').toLowerCase();
      const score = Number(row.score);
      return Object.assign({}, row, {
        band: BANDS.includes(band) ? band : 'unknown',
        score: Number.isFinite(score) ? Math.max(0, Math.min(100, Math.round(score))) : 0
      });
    });
}

function showNotice(reason) {
  const notice = $('notice');
  notice.classList.remove('hidden');
  $('notice-text').textContent =
    'showing a small built-in sample (' + reason + '). run `make scan`, then reload this page.';
}

/* --------------------------------------------------------------- rendering */
function renderSource() {
  const live = state.live;
  const source = $('source');
  source.classList.toggle('sample', !live);
  const generated = state.snapshot && state.snapshot.generated_at;
  if (live && generated) {
    const date = new Date(generated);
    const stamp = Number.isNaN(date.getTime())
      ? generated
      : date.toISOString().slice(0, 16).replace('T', ' ') + ' utc';
    $('source-label').textContent = 'live snapshot · ' + state.rows.length + ' tokens · ' + stamp;
    $('footer-meta').textContent = 'snapshot ' + stamp + ' · schema ' + (state.snapshot.schema_version || '?');
  } else {
    $('source-label').textContent = 'sample fallback · run make scan';
    $('footer-meta').textContent = 'no live snapshot loaded';
  }
}

function computeSummary() {
  const bands = { solid: 0, thin: 0, risky: 0, unknown: 0 };
  const scores = [];
  let liquidity = 0;
  state.rows.forEach((row) => {
    bands[row.band] = (bands[row.band] || 0) + 1;
    if (row.band !== 'unknown') scores.push(row.score);
    if (Number.isFinite(Number(row.liquidity_usd))) liquidity += Number(row.liquidity_usd);
  });
  scores.sort((a, b) => a - b);
  const median = scores.length
    ? (scores.length % 2
        ? scores[Math.floor(scores.length / 2)]
        : (scores[scores.length / 2 - 1] + scores[scores.length / 2]) / 2)
    : null;
  return {
    tokens: state.rows.length,
    scored: scores.length,
    bands,
    median_score: median === null ? null : Math.round(median * 10) / 10,
    total_liquidity_usd: liquidity
  };
}

function renderStats() {
  const summary = Object.assign(computeSummary(), (state.snapshot && state.snapshot.summary) || {});
  const bands = Object.assign({ solid: 0, thin: 0, risky: 0, unknown: 0 }, summary.bands || {});
  const cards = [
    { k: 'tokens · ' + bands.unknown + ' unknown', v: fmtInt(summary.tokens), cls: '' },
    { k: 'median score', v: summary.median_score == null ? '—' : summary.median_score, cls: '' },
    { k: 'solid', v: bands.solid, cls: 'solid' },
    { k: 'thin', v: bands.thin, cls: 'thin' },
    { k: 'risky', v: bands.risky, cls: 'risky' },
    { k: 'dex liquidity', v: fmtMoney(summary.total_liquidity_usd), cls: '' }
  ];
  $('stats').innerHTML = cards
    .map((card) => (
      '<div class="stat"><span class="k">' + esc(card.k) + '</span>' +
      '<span class="v ' + card.cls + '">' + esc(String(card.v)) + '</span></div>'
    ))
    .join('');
}

function renderSignals() {
  const host = $('signals');
  if (!host) return;
  const rows = state.rows;
  const withLiq = rows.filter((r) => number(r.liquidity_usd) != null);
  const scored = rows.filter((r) => r.band !== 'unknown');
  const pick = (arr, better) => (arr.length ? arr.reduce((a, b) => (better(a, b) ? a : b)) : null);
  const best = pick(scored.filter((r) => number(r.liquidity_usd) != null),
    (a, b) => (number(a.score) || 0) >= (number(b.score) || 0) && number(a.liquidity_usd) > number(b.liquidity_usd));
  const turnover = pick(withLiq.filter((r) => number(r.vol_liq_ratio) != null),
    (a, b) => number(a.vol_liq_ratio) >= number(b.vol_liq_ratio));
  const thin = pick(withLiq, (a, b) => number(a.liquidity_usd) <= number(b.liquidity_usd));
  const conc = pick(rows.filter((r) => number(r.top10_holder_pct) != null),
    (a, b) => number(a.top10_holder_pct) >= number(b.top10_holder_pct));
  const items = [];
  if (best) items.push({ k: 'strongest long tail', v: best.symbol, d: best.score + '/100 · ' + fmtMoney(best.liquidity_usd) + ' liquidity' });
  if (turnover) items.push({ k: 'highest turnover', v: turnover.symbol, d: fmtRatio(turnover.vol_liq_ratio) + ' vol/liq · rotate with care' });
  if (thin) items.push({ k: 'thinnest pool', v: thin.symbol, d: fmtMoney(thin.liquidity_usd) + ' onchain liquidity' });
  if (conc) items.push({ k: 'most concentrated', v: conc.symbol, d: number(conc.top10_holder_pct).toFixed(1) + '% held by top 10' });
  host.innerHTML = items
    .map((it) => (
      '<div class="signal"><span class="sk">' + esc(it.k) + '</span>' +
      '<span class="sv">' + esc(it.v) + '</span>' +
      '<span class="sd">' + esc(it.d) + '</span></div>'
    ))
    .join('');
}

function renderTable() {
  const rows = sortedRows(filteredRows());
  const body = $('token-body');
  body.innerHTML = rows.map((row) => {
    const band = row.band;
    const score = row.score;
    return (
      '<tr>' +
        '<td data-label="symbol"><div class="sym">' +
          '<span class="s">' + esc(symbol(row)) + '</span>' +
          '<span class="n">' + esc(row.name || '') + '</span>' +
          (row.market_cap_rank != null ? '<span class="rank">#' + esc(String(row.market_cap_rank)) + '</span>' : '') +
        '</div></td>' +
        '<td class="num" data-label="price">' + esc(fmtPrice(row.price_usd)) + '</td>' +
        '<td class="num" data-label="mcap">' + esc(fmtMoney(row.market_cap)) + '</td>' +
        '<td class="num" data-label="volume">' + esc(fmtMoney(row.volume_24h)) + '</td>' +
        '<td class="num" data-label="liquidity">' + esc(fmtMoney(row.liquidity_usd)) + '</td>' +
        '<td class="num" data-label="vol/liq">' + esc(fmtRatio(turnover(row))) + '</td>' +
        '<td class="num" data-label="score"><div class="score-cell">' +
          '<span class="num-score">' + score + '</span>' +
          '<span class="meter ' + band + '" aria-hidden="true"><i style="width:' + score + '%"></i></span>' +
        '</div></td>' +
        '<td data-label="band"><span class="badge ' + band + '">' + band + '</span></td>' +
      '</tr>'
    );
  }).join('');

  $('count').textContent = rows.length + ' of ' + state.rows.length + ' tokens';
  $('empty').classList.toggle('hidden', rows.length > 0);
  updateSortHeaders();
}

function filteredRows() {
  const { minScore, band, q } = state.filters;
  const needle = q.trim().toLowerCase();
  return state.rows.filter((row) => {
    if (row.score < minScore) return false;
    if (band !== 'all' && row.band !== band) return false;
    if (!needle) return true;
    const haystack = [
      row.symbol, row.name, row.id, row.address
    ].filter(Boolean).join(' ').toLowerCase();
    return haystack.includes(needle);
  });
}

function sortedRows(rows) {
  const { key, dir } = state.sort;
  const sorted = rows.slice().sort((a, b) => {
    let left = sortValue(a, key);
    let right = sortValue(b, key);
    if (left === right) return symbol(a).localeCompare(symbol(b));
    if (left == null) return 1;
    if (right == null) return -1;
    if (typeof left === 'string' || typeof right === 'string') {
      return String(left).localeCompare(String(right)) * dir;
    }
    return (left - right) * dir;
  });
  return sorted;
}

function sortValue(row, key) {
  if (key === 'symbol') return symbol(row);
  if (key === 'band') return BANDS.indexOf(row.band);
  const value = Number(row[key]);
  return Number.isFinite(value) ? value : null;
}

function updateSortHeaders() {
  document.querySelectorAll('#token-table thead button').forEach((button) => {
    const active = button.dataset.key === state.sort.key;
    button.dataset.active = active ? 'true' : 'false';
    button.dataset.dir = active ? (state.sort.dir === -1 ? 'desc' : 'asc') : '';
    const th = button.closest('th');
    if (th) th.setAttribute('aria-sort', active ? (state.sort.dir === -1 ? 'descending' : 'ascending') : 'none');
  });
}

/* ----------------------------------------------------------------- filters */
function wireControls() {
  $('min-score').addEventListener('input', (event) => {
    state.filters.minScore = Number(event.target.value) || 0;
    $('min-score-value').textContent = String(state.filters.minScore);
    renderTable();
  });

  $('band-filter').addEventListener('change', (event) => {
    state.filters.band = event.target.value;
    renderTable();
  });

  $('search').addEventListener('input', (event) => {
    state.filters.q = event.target.value;
    renderTable();
  });

  $('reset').addEventListener('click', () => {
    state.filters = { minScore: 0, band: 'all', q: '' };
    $('min-score').value = '0';
    $('min-score-value').textContent = '0';
    $('band-filter').value = 'all';
    $('search').value = '';
    renderTable();
  });

  document.querySelectorAll('#token-table thead button').forEach((button) => {
    button.addEventListener('click', () => {
      const key = button.dataset.key;
      if (state.sort.key === key) {
        state.sort.dir *= -1;
      } else {
        state.sort.key = key;
        state.sort.dir = ['symbol', 'band'].includes(key) ? 1 : -1;
      }
      renderTable();
    });
  });

  $('ask-form').addEventListener('submit', (event) => {
    event.preventDefault();
    const input = $('ask-input');
    const query = input.value.trim();
    if (!query) return;
    ask(query);
    input.value = '';
  });

  document.querySelectorAll('#chips button').forEach((button) => {
    button.addEventListener('click', () => {
      const query = button.dataset.query;
      $('ask-input').value = query;
      ask(query);
      $('ask-input').value = '';
    });
  });
}

/* -------------------------------------------------------------------- chat */
function ask(query) {
  addMessage('you', query);
  let result;
  try {
    result = runAgent(query);
  } catch (error) {
    result = { answer: 'agent error: ' + error.message, rows: [] };
  }
  addMessage('long-tail', result.answer, result.rows);
}

function addMessage(who, text, rows) {
  const log = $('chat-log');
  const message = document.createElement('div');
  message.className = 'msg ' + (who === 'you' ? 'user' : 'bot');
  const label = document.createElement('span');
  label.className = 'who';
  label.textContent = who;
  const body = document.createElement('p');
  body.textContent = text;
  message.appendChild(label);
  message.appendChild(body);

  if (Array.isArray(rows) && rows.length) {
    const mini = document.createElement('div');
    mini.className = 'mini';
    rows.slice(0, 8).forEach((row) => {
      const line = document.createElement('div');
      line.className = 'mini-row';
      const name = document.createElement('span');
      name.className = 'ms';
      name.textContent = symbol(row);
      const score = document.createElement('span');
      score.className = 'mscore';
      score.textContent = row.score + '/100';
      const badge = document.createElement('span');
      badge.className = 'badge ' + row.band;
      badge.textContent = row.band;
      line.appendChild(name);
      line.appendChild(score);
      line.appendChild(badge);
      mini.appendChild(line);
    });
    if (rows.length > 8) {
      const line = document.createElement('div');
      line.className = 'mini-row';
      const more = document.createElement('span');
      more.className = 'ms';
      more.textContent = '+' + (rows.length - 8) + ' more';
      line.appendChild(more);
      mini.appendChild(line);
    }
    message.appendChild(mini);
  }

  log.appendChild(message);
  log.scrollTop = log.scrollHeight;
}

/* ----------------------------------------------------- js port of agent.py */
function runAgent(query) {
  const rows = state.rows;
  const original = String(query || '').trim();
  const q = original.toLowerCase().replace(/\u2019/g, "'").replace(/\s+/g, ' ');
  if (!q) return { answer: 'ask me about the snapshot. try "top 5" or "is bonk real".', rows: [], intent: 'help' };
  if (!rows.length) return { answer: 'this snapshot has no rows — run `make scan` to populate it.', rows: [], intent: 'empty' };

  let match;
  const counts = bandCounts(rows);

  if (/\b(?:how many|count|number of)\b/.test(q)) {
    const bandMatch = q.match(/\b(solid|thin|risky|unknown)\b/);
    if (bandMatch) {
      const band = bandMatch[1];
      const matches = rows.filter((row) => row.band === band);
      let answer = matches.length + ' of ' + rows.length + ' tokens are in the ' + band + ' band.';
      answer += matches.length ? ' ' + listLabels(matches, 6) + '.' : ' no tokens in this snapshot match.';
      answer += ' solid ' + counts.solid + ' / thin ' + counts.thin + ' / risky ' + counts.risky + ' / unknown ' + counts.unknown + '.';
      return { answer: answer, rows: matches, intent: 'band_count' };
    }
    if (q.includes('token')) {
      return {
        answer: rows.length + ' tokens: solid ' + counts.solid + ', thin ' + counts.thin + ', risky ' + counts.risky + ', unknown ' + counts.unknown + '.',
        rows: rows,
        intent: 'count'
      };
    }
  }

  match = q.match(/(?:min(?:imum)?\s+)?score\s*(?:is\s*)?(above|over|greater than|>=|>|at least|below|under|less than|<=|<)\s*(\d+)/);
  if (!match) {
    match = q.match(/(?:min(?:imum)?\s+score|score\s+of\s+at\s+least)\s*(\d+)/);
    if (match) {
      const threshold = Number(match[1]);
      const matches = rows.filter((row) => row.score >= threshold);
      return {
        answer: matches.length + ' tokens score at least ' + threshold + '.' + (matches.length ? ' ' + listLabels(matches, 8) + '.' : ''),
        rows: matches,
        intent: 'score_threshold'
      };
    }
  } else {
    const operator = match[1];
    const threshold = Number(match[2]);
    let matches = rows.filter((row) => compare(row.score, operator, threshold));
    matches = matches.sort(byScoreDesc);
    return {
      answer: matches.length + ' tokens have a score ' + operator + ' ' + threshold + '.' + (matches.length ? ' ' + listLabels(matches) + '.' : ''),
      rows: matches,
      intent: 'score_threshold'
    };
  }

  match = q.match(/score\s+(?:of|for)\s+\$?([a-z0-9._-]+)/) || q.match(/what(?:'s| is) the score (?:of|for)\s+\$?([a-z0-9._-]+)/);
  if (match) return scoreAnswer(findTokens(rows, match[1]), original, match[1]);

  match = q.match(/^(?:is|are)\s+(.+?)\s+(?:real|legit|legitimate|safe|a scam|trustworthy)\??$/);
  if (match) return realAnswer(findTokens(rows, match[1]), original, match[1]);

  if (/^(why |explain )/.test(q)) {
    let needle = q.replace(/^(?:why|explain)\s+(?:is\s+|does\s+)?/, '');
    needle = needle.replace(/\s+(?:risky|thin|solid|unknown|scored?|score|so\s+\w+)\b.*$/, '');
    const matches = findTokens(rows, needle);
    if (matches.length) {
      const row = matches[0];
      const reasons = (row.reasons || []).slice();
      if (row.flags && row.flags.length) reasons.push('flags: ' + row.flags.join(', '));
      return {
        answer: symbol(row) + ' scores ' + row.score + ' (' + row.band + '). why: ' + (reasons.join('; ') || 'no reasons recorded'),
        rows: matches,
        intent: 'explain'
      };
    }
  }

  match = q.match(/(?:volume\s*\/\s*liquidity|vol\s*\/\s*liq|v\s*\/\s*l|turnover)(?:\s+ratio)?\s*(above|over|greater than|>=|>|at least|below|under|less than|<=|<)?\s*\$?([0-9]*\.?[0-9]+)\s*[x%]?/);
  if (match) {
    const operator = match[1] || 'above';
    const threshold = Number(match[2]);
    let matches = rows.filter((row) => compare(turnover(row), operator, threshold));
    matches.sort((a, b) => (turnover(b) || 0) - (turnover(a) || 0));
    let answer = matches.length + ' tokens have volume/liquidity ' + operator + ' ' + threshold.toFixed(2) + 'x.';
    if (matches.length) {
      answer += ' ' + listLabels(matches) + '.';
      if (threshold >= 10 && ['above', 'over', '>', '>=', 'at least'].includes(operator)) {
        answer += ' turnover above 10x is flagged as possible wash trading.';
      }
    }
    return { answer: answer, rows: matches, intent: 'turnover' };
  }

  if (/\b(?:highest|most)\s+(?:turnover|volume\/liquidity|vol\/liq)/.test(q)) {
    let matches = rows.filter((row) => turnover(row) != null);
    matches = matches.sort((a, b) => (turnover(b) || 0) - (turnover(a) || 0)).slice(0, 10);
    return { answer: 'highest volume/liquidity: ' + (listLabels(matches) || 'no data') + '.', rows: matches, intent: 'turnover_top' };
  }

  match = q.match(/(?:priced?|price|trading|costs?)\s*(?:is\s*)?(under|below|less than|<=|<|over|above|greater than|>=|>)\s*\$?([0-9.,]+)\s*([kmb])?/);
  if (!match && !/\b(?:liquidity|market\s*cap|mcap|score|turnover|volume)\b/.test(q)) {
    match = q.match(/\b(under|below|less than)\s+\$([0-9.,]+)\s*([kmb])?/);
  }
  if (match) {
    const operator = match[1];
    const threshold = parseNumber(match[2] + (match[3] || ''));
    let matches = rows.filter((row) => compare(number(row.price_usd), operator, threshold));
    matches.sort((a, b) => (number(a.price_usd) || 0) - (number(b.price_usd) || 0));
    return {
      answer: matches.length + ' tokens are priced ' + operator + ' ' + fmtPrice(threshold) + '.' + (matches.length ? ' ' + listLabels(matches) + '.' : ''),
      rows: matches,
      intent: 'price'
    };
  }

  match = q.match(/(?:onchain\s+|dex\s+)?liquidity\s*(above|over|greater than|>=|>|at least|below|under|less than|<=|<)\s*\$?([0-9.,]+)\s*([kmb])?/);
  if (match) {
    const operator = match[1];
    const threshold = parseNumber(match[2] + (match[3] || ''));
    let matches = rows.filter((row) => compare(number(row.liquidity_usd), operator, threshold));
    matches.sort((a, b) => (number(b.liquidity_usd) || 0) - (number(a.liquidity_usd) || 0));
    return {
      answer: matches.length + ' tokens have liquidity ' + operator + ' ' + fmtMoney(threshold) + '.' + (matches.length ? ' ' + listLabels(matches) + '.' : ''),
      rows: matches,
      intent: 'liquidity'
    };
  }

  match = q.match(/(?:market\s*cap|mcap|capitalization)\s*(above|over|greater than|>=|>|at least|below|under|less than|<=|<)\s*\$?([0-9.,]+)\s*([kmb])?/);
  if (match) {
    const operator = match[1];
    const threshold = parseNumber(match[2] + (match[3] || ''));
    let matches = rows.filter((row) => compare(number(row.market_cap), operator, threshold));
    matches.sort((a, b) => (number(b.market_cap) || 0) - (number(a.market_cap) || 0));
    return {
      answer: matches.length + ' tokens have market cap ' + operator + ' ' + fmtMoney(threshold) + '.' + (matches.length ? ' ' + listLabels(matches) + '.' : ''),
      rows: matches,
      intent: 'market_cap'
    };
  }

  match = q.match(/\b(solid|thin|risky|unknown)\b/);
  if (match && /\b(?:show|which|list|find|give|tokens?|ones?|band)\b/.test(q)) {
    const band = match[1];
    let matches = rows.filter((row) => row.band === band).sort(byScoreDesc);
    return {
      answer: matches.length + ' tokens are in the ' + band + ' band. ' + (matches.length ? listLabels(matches) : 'none.'),
      rows: matches,
      intent: 'band'
    };
  }

  let topMatch = q.match(/\btop\s+(\d+)\b/) || q.match(/\b(\d+)\s+(?:highest|best|top)/);
  const wantsTop = topMatch || /\b(?:top|best|highest)[- ]?scor/.test(q) || /\btop\s+tokens?\b/.test(q);
  if (wantsTop) {
    const count = Math.max(1, Math.min(100, topMatch ? Number(topMatch[1]) : 10));
    const matches = rows.slice().sort(byScoreDesc).slice(0, count);
    let answer = 'top ' + matches.length + ' highest-scoring tokens: ' + listLabels(matches, count) + '.';
    if (matches.some((row) => row.band === 'unknown')) answer += ' (unknown-band rows have missing liquidity data.)';
    return { answer: answer, rows: matches, intent: 'top' };
  }

  if (/\b(?:lowest|worst)[- ]?scor/.test(q)) {
    let count = 10;
    const countMatch = q.match(/\b(\d+)\s+(?:lowest|worst)/);
    if (countMatch) count = Math.max(1, Math.min(100, Number(countMatch[1])));
    const matches = rows.slice().sort((a, b) => a.score - b.score).slice(0, count);
    return { answer: 'lowest-scoring tokens: ' + listLabels(matches) + '.', rows: matches, intent: 'bottom' };
  }

  let cleaned = q.replace(/^(?:show|find|search|lookup|look up|tell me about|what about|what is|what's|info on|get)\s+(?:me\s+)?(?:the\s+)?/, '');
  cleaned = cleaned.replace(/\s+(?:token|coin|score|info)\??$/, '');
  let matches = findTokens(rows, cleaned);
  if (!matches.length) matches = findTokens(rows, q);
  if (matches.length) return scoreAnswer(matches, original, cleaned || q);

  return {
    answer: 'i didn\'t catch that. try: "top 5", "highest scoring", "volume/liquidity above 3", "tokens priced under $0.01", "how many risky tokens are there", "score of bonk", "is bonk real", or a symbol.',
    rows: [],
    intent: 'help'
  };
}

function scoreAnswer(matches, original, needle) {
  if (!matches.length) {
    return { answer: 'no token matching "' + needle + '" in this snapshot.', rows: [], intent: 'not_found' };
  }
  if (matches.length > 1) {
    matches = matches.slice().sort(byScoreDesc);
    return {
      answer: matches.length + ' tokens match "' + needle + '" (symbols can collide): ' + listLabels(matches) + '.',
      rows: matches,
      intent: 'score'
    };
  }
  const row = matches[0];
  const summary = summaryLine(row);
  let bandReason = String(row.band_reason || '').trim();
  if (bandReason && !/[.!?]$/.test(bandReason)) bandReason += '.';
  return {
    answer: symbol(row) + ' scores ' + row.score + '/100 (' + row.band + '). ' + bandReason + (summary ? ' ' + summary + '.' : ''),
    rows: matches,
    intent: 'score'
  };
}

function realAnswer(matches, original, needle) {
  if (!matches.length) {
    return { answer: 'no token matching "' + needle + '" in this snapshot.', rows: [], intent: 'not_found' };
  }
  if (matches.length > 1) {
    matches = matches.slice().sort(byScoreDesc);
    return {
      answer: matches.length + ' tokens match "' + needle + '". scores: ' + listLabels(matches) + '.',
      rows: matches,
      intent: 'real'
    };
  }
  const row = matches[0];
  const verdict = {
    solid: 'looks real by these signals',
    thin: 'is real but thin — the market is shallow',
    risky: 'shows high risk signals',
    unknown: 'cannot be verified: not enough liquidity data'
  }[row.band] || 'cannot be verified';
  let answer = symbol(row) + ' ' + verdict + ': score ' + row.score + '/100 (' + row.band + ').';
  const summary = summaryLine(row);
  if (summary) answer += ' ' + summary + '.';
  const reasons = (row.reasons || []).slice(0, 4);
  if (reasons.length) answer += ' why: ' + reasons.join('; ') + '.';
  return { answer: answer, rows: matches, intent: 'real' };
}

/* ------------------------------------------------------------ agent utils */
function symbol(row) {
  return String(row.symbol || row.id || '?').toLowerCase();
}

function number(value) {
  if (value === null || value === undefined || value === '') return null;
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : null;
}

function turnover(row) {
  const explicit = number(row.vol_liq_ratio);
  if (explicit != null) return explicit;
  const volume = number(row.turnover_volume_usd) != null ? number(row.turnover_volume_usd) : number(row.volume_24h);
  const liquidity = number(row.liquidity_usd);
  if (volume != null && liquidity != null && liquidity !== 0) return volume / liquidity;
  return null;
}

function compare(value, operator, threshold) {
  if (value == null || threshold == null || !Number.isFinite(threshold)) return false;
  const op = String(operator || 'above').toLowerCase();
  if (['above', 'over', 'greater than', '>'].includes(op)) return value > threshold;
  if (['>=', 'at least', 'min', 'minimum'].includes(op)) return value >= threshold;
  if (['below', 'under', 'less than', '<'].includes(op)) return value < threshold;
  if (['at most', '<=', 'max', 'maximum'].includes(op)) return value <= threshold;
  return value >= threshold;
}

function findTokens(rows, text) {
  let needle = String(text || '').toLowerCase().replace(/\s+/g, ' ').trim();
  needle = needle.replace(/^[\s$]+|[\s$?.,'"]+$/g, '');
  if (!needle) return [];
  let matches = rows.filter((row) => symbol(row) === needle);
  if (matches.length) return matches;
  matches = rows.filter((row) => String(row.name || '').toLowerCase() === needle);
  if (matches.length) return matches;
  const words = needle.match(/[a-z0-9._-]{2,}/g) || [];
  for (const word of words) {
    matches = rows.filter((row) => symbol(row) === word);
    if (matches.length) return matches;
  }
  const byName = rows.filter((row) => needle && String(row.name || '').toLowerCase().includes(needle));
  return byName.length === 1 ? byName : [];
}

function bandCounts(rows) {
  const counts = { solid: 0, thin: 0, risky: 0, unknown: 0 };
  rows.forEach((row) => { counts[row.band] = (counts[row.band] || 0) + 1; });
  return counts;
}

function listLabels(rows, limit) {
  const max = limit || 8;
  const labels = rows.slice(0, max).map((row) => symbol(row) + ' (' + row.score + ', ' + row.band + ')');
  if (rows.length > max) labels.push('+' + (rows.length - max) + ' more');
  return labels.join(', ');
}

function summaryLine(row) {
  const parts = [];
  const liquidity = number(row.liquidity_usd);
  const ratio = turnover(row);
  const top10 = number(row.top10_holder_pct);
  if (liquidity != null) parts.push('liquidity ' + fmtMoney(liquidity));
  if (ratio != null) parts.push(ratio.toFixed(2) + 'x turnover');
  if (top10 != null) parts.push('top-10 holders ' + top10.toFixed(1) + '%');
  if (row.flags && row.flags.length) parts.push('flags: ' + row.flags.slice(0, 3).join(', '));
  return parts.join('; ');
}

function byScoreDesc(a, b) {
  return b.score - a.score || symbol(a).localeCompare(symbol(b));
}

function parseNumber(text) {
  if (text == null) return null;
  const cleaned = String(text).toLowerCase().replace(/,/g, '').replace(/\$/g, '').trim();
  const match = cleaned.match(/^([0-9]*\.?[0-9]+)\s*([kmb])?/);
  if (!match) return null;
  const base = Number(match[1]);
  if (!Number.isFinite(base)) return null;
  const multiplier = { k: 1e3, m: 1e6, b: 1e9 }[match[2] || ''] || 1;
  return base * multiplier;
}

/* --------------------------------------------------------------- formatting */
function fmtMoney(value) {
  const num = number(value);
  if (num == null) return '—';
  const sign = num < 0 ? '-' : '';
  const abs = Math.abs(num);
  if (abs >= 1e9) return sign + '$' + (abs / 1e9).toFixed(2) + 'b';
  if (abs >= 1e6) return sign + '$' + (abs / 1e6).toFixed(2) + 'm';
  if (abs >= 1e3) return sign + '$' + (abs / 1e3).toFixed(1) + 'k';
  return sign + '$' + abs.toFixed(2);
}

function fmtPrice(value) {
  const num = number(value);
  if (num == null) return '—';
  if (num >= 1) return '$' + num.toFixed(2);
  if (num >= 0.01) return '$' + num.toFixed(4);
  const text = '$' + num.toFixed(10);
  return text.replace(/0+$/, '');
}

function fmtRatio(value) {
  const num = number(value);
  return num == null ? '—' : num.toFixed(2) + 'x';
}

function fmtInt(value) {
  const num = number(value);
  return num == null ? '—' : Math.round(num).toLocaleString('en-US');
}

function esc(value) {
  return String(value)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

boot();
