/**
 * Display rules for the market categories (REQ-47, API_CONTRACT §8.1).
 *
 * Prices arrive as decimal strings. They are shown as returned: the digits are
 * only grouped and trailing zeros past two decimals dropped, never rounded or
 * converted to binary floats. A change percent is rounded to 2 decimals for
 * display (REQ-34 d), as text.
 */

import { NOT_AVAILABLE } from './market-fields.js?v=16.6';
import { roundDecimalString } from './ledger-format.js?v=16.6';

export { NOT_AVAILABLE };

export const CATEGORIES = Object.freeze(['gold_tr', 'commodity', 'bist100', 'sp500', 'crypto']);

/** Names used in the UI. */
export const CATEGORY_NAMES = Object.freeze({
    gold_tr: 'Turkish Gold',
    commodity: 'Commodities',
    bist100: 'BIST 100',
    sp500: 'S&P 500',
    crypto: 'Crypto',
});

export const DEFAULT_CATEGORY = 'bist100';
export const QUERY_MAX_LENGTH = 40;
export const PAGE_SIZE = 50;

const DECIMAL = /^(-?)(\d+)(?:\.(\d+))?$/;

export function isCategory(value) {
    return CATEGORIES.includes(value);
}

export function categoryName(category) {
    return CATEGORY_NAMES[category] || null;
}

/** "Not in the S&P 500 list" for a search result outside its category's list (D10). */
export function unlistedText(category) {
    const name = categoryName(category);
    return name ? `Not in the ${name} list` : 'Not in a current list';
}

/**
 * A decimal string as returned, for display: thousands grouped, trailing zeros
 * past two decimals dropped. No rounding.
 *
 * @param {unknown} value e.g. "42360.100000"
 * @returns {string | null} e.g. "42,360.10"; null when not a decimal string
 */
export function decimalText(value) {
    if (typeof value !== 'string') return null;
    const match = DECIMAL.exec(value.trim());
    if (!match) return null;
    const [, sign, whole, fraction = ''] = match;
    let kept = fraction.replace(/0+$/, '');
    if (fraction.length > 0) kept = kept.padEnd(2, '0');
    const grouped = whole.replace(/^0+(?=\d)/, '').replace(/\B(?=(\d{3})+(?!\d))/g, ',');
    return `${sign}${grouped}${kept ? `.${kept}` : ''}`;
}

/** An amount with its currency code, e.g. "92.33 USD"; NOT_AVAILABLE when null. */
export function priceText(value, currency) {
    const text = decimalText(value);
    if (text === null) return NOT_AVAILABLE;
    return currency ? `${text} ${currency}` : text;
}

/** A whole count such as volume: "9471518.0" gives "9,471,518". */
export function countText(value) {
    const rounded = roundDecimalString(typeof value === 'string' ? value : null, 0);
    if (rounded === null) return NOT_AVAILABLE;
    return rounded.replace(/\B(?=(\d{3})+(?!\d))/g, ',');
}

/**
 * @param {unknown} value percent as a decimal string, e.g. "7.828"
 * @returns {{ text: string, direction: 'up'|'down'|'flat'|null }}
 */
export function changeText(value) {
    const rounded = roundDecimalString(typeof value === 'string' ? value : null, 2);
    if (rounded === null) return { text: NOT_AVAILABLE, direction: null };
    if (!/[1-9]/.test(rounded)) return { text: '0.00%', direction: 'flat' };
    if (rounded.startsWith('-')) return { text: `${rounded}%`, direction: 'down' };
    return { text: `+${rounded}%`, direction: 'up' };
}

// ---------- Freshness and time ----------

const FRESHNESS_LABELS = Object.freeze({
    realtime: 'Real-time',
    delayed: 'Delayed',
    end_of_day: 'End of day',
    stale: 'Stale',
});

export function freshnessLabel(freshness) {
    return FRESHNESS_LABELS[freshness] || null;
}

/**
 * An ISO-8601 time in the viewer's local time zone, e.g. "7 Dec, 12:54".
 * A time without a zone is read as UTC (API_CONTRACT §4).
 *
 * @returns {string | null} null when missing or not a time
 */
export function localTimeText(iso, locale = 'en-GB') {
    if (typeof iso !== 'string' || iso === '') return null;
    const hasZone = /(Z|[+-]\d{2}:?\d{2})$/.test(iso);
    const moment = new Date(hasZone || !iso.includes('T') ? iso : `${iso}Z`);
    if (Number.isNaN(moment.getTime())) return null;
    return moment.toLocaleString(locale, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
}

/** "Delayed · 7 Dec, 12:54"; parts that are missing are left out. */
export function freshnessLine(asOf, freshness) {
    const parts = [freshnessLabel(freshness), localTimeText(asOf)].filter(Boolean);
    return parts.length > 0 ? parts.join(' · ') : NOT_AVAILABLE;
}

// ---------- Queries ----------

/**
 * Query string for GET /api/v1/market. A blank q is left out; q is cut to the
 * API's 40-character limit.
 *
 * @returns {string} e.g. "category=bist100&limit=50&offset=0"
 */
export function marketQuery({ category = null, q = '', sort = null, limit = PAGE_SIZE, offset = 0 } = {}) {
    const params = new URLSearchParams();
    if (isCategory(category)) params.set('category', category);
    const text = typeof q === 'string' ? q.trim().slice(0, QUERY_MAX_LENGTH) : '';
    if (text !== '') params.set('q', text);
    if (sort) params.set('sort', sort);
    params.set('limit', String(limit));
    params.set('offset', String(Math.max(0, offset)));
    return params.toString();
}

// ---------- Sidebar state ----------


/** "101 instruments"; "1 instrument". */
export function countLabel(count) {
    if (!Number.isInteger(count) || count < 0) return NOT_AVAILABLE;
    return `${count.toLocaleString('en-US')} ${count === 1 ? 'instrument' : 'instruments'}`;
}

/** "Updated 7 Dec, 12:54", or "No prices yet" for a category without prices. */
export function updatedText(asOf) {
    const time = localTimeText(asOf);
    return time ? `Updated ${time}` : 'No prices yet';
}

// ---------- Asset sheet ----------

/**
 * Categories the watchlist API can hold (API_CONTRACT §2.8: BIST, US,
 * commodities). REQ-53 / D12: the sheet hides the watchlist button for crypto
 * and gold until REQ-51; "Add to portfolio" stays for every category.
 */
const WATCHLIST_CATEGORIES = new Set(['bist100', 'sp500', 'commodity']);

export function watchlistSupported(category) {
    return WATCHLIST_CATEGORIES.has(category);
}

// ---------- Category views (REQ-47 part 2) ----------

/** The API's four sort orders (§8.1), with their labels. */
export const SORT_OPTIONS = Object.freeze([
    { value: 'symbol', label: 'Symbol, A to Z' },
    { value: 'name', label: 'Name, A to Z' },
    { value: 'change_pct_desc', label: 'Change, highest first' },
    { value: 'change_pct_asc', label: 'Change, lowest first' },
]);
export const DEFAULT_SORT = 'symbol';

export function isSort(value) {
    return SORT_OPTIONS.some((option) => option.value === value);
}

/** "51 to 100 of 101"; "No results" when the page is empty. */
export function rangeText(offset, shown, total) {
    if (!Number.isInteger(total) || total <= 0 || !Number.isInteger(shown) || shown <= 0) return 'No results';
    const first = offset + 1;
    const last = Math.min(offset + shown, total);
    return `${first.toLocaleString('en-US')} to ${last.toLocaleString('en-US')} of ${total.toLocaleString('en-US')}`;
}

const UNIT_PHRASES = Object.freeze({
    gram: 'per gram', piece: 'per piece', troy_oz: 'per troy ounce',
    coin: 'per coin', share: 'per share', unit: 'per unit',
});

export function unitPhrase(unit) {
    return UNIT_PHRASES[unit] || null;
}

const CRYPTO_BASIS = Object.freeze({
    try_pair: 'From the TRY trading pair',
    usdt_try_rate: 'Converted at the USDT/TRY rate',
    usd_try_rate: 'Converted at the USD/TRY rate',
});

/** How a crypto TRY price was obtained; null when there is no TRY price. */
export function cryptoBasisText(basis) {
    return CRYPTO_BASIS[basis] || null;
}

/**
 * The quote a crypto row leads with: USDT when the exchange sent it; in the
 * fallback the price is in USD and is labelled USD, never USDT.
 */
export function cryptoQuote(item) {
    const crypto = item && item.crypto;
    if (crypto && typeof crypto.price_usdt === 'string') return { value: crypto.price_usdt, currency: 'USDT' };
    return { value: item ? item.price : null, currency: item && item.currency ? item.currency : null };
}

// ---------- Investor lenses (REQ-47 part 4, API_CONTRACT §8.2-§8.3) ----------

export const LENSES = Object.freeze([
    { id: 'darvas-box', name: 'Darvas Box', categories: ['bist100', 'sp500'] },
    { id: 'turtle-trading', name: 'Turtle Trading', categories: ['bist100', 'sp500', 'commodity', 'crypto', 'gold_tr'] },
    { id: 'seykota-systematic-trend', name: 'Seykota trend', categories: ['gold_tr', 'commodity', 'bist100', 'sp500', 'crypto'] },
    { id: 'minervini-vcp', name: 'Minervini VCP', categories: ['bist100', 'sp500'] },
]);

/** The lenses that apply to a category (§8.3); other lenses are not offered. */
export function lensesFor(category) {
    return LENSES.filter((lens) => lens.categories.includes(category));
}

const STANCE_CLASSES = Object.freeze({
    aligned: 'is-aligned', mixed: 'is-mixed', not_aligned: 'is-not-aligned', insufficient_data: 'is-insufficient',
});

export function stanceClass(stance) {
    return STANCE_CLASSES[stance] || 'is-insufficient';
}

/** "AI generated" or "Template", from generated_by and is_fallback. */
export function lensSourceLabel(body) {
    if (!body || typeof body !== 'object') return null;
    if (body.is_fallback === true || body.generated_by === 'template') return 'Template';
    return typeof body.generated_by === 'string' && body.generated_by !== '' ? 'AI generated' : null;
}

/** A fact value with its unit: "312.50 TRY", "12.5%", "252 sessions"; text values as sent. */
export function factValueText(fact) {
    if (!fact || fact.value === null || fact.value === undefined || fact.value === '') return NOT_AVAILABLE;
    const value = decimalText(String(fact.value)) ?? String(fact.value);
    if (!fact.unit) return value;
    return fact.unit === '%' ? `${value}%` : `${value} ${fact.unit}`;
}

/**
 * The text for a failed lens request. 422 hides the lens (it does not apply);
 * 429 gives the retry time; anything else is the API's text or a fixed line.
 *
 * @returns {{ text: string, hideLens: boolean }}
 */
export function lensErrorText(result) {
    const detail = result ? result.detail : null;
    if (result && result.status === 422 && detail && detail.code === 'lens_not_applicable') {
        return { text: 'This view does not apply to this instrument.', hideLens: true };
    }
    if (result && result.status === 429) {
        const wait = Number.isInteger(result.retryAfter) ? result.retryAfter : null;
        return { text: wait === null ? 'Too many requests. Try again shortly.' : `Too many requests. Try again in ${wait} s.`, hideLens: false };
    }
    if (result && result.status === 409 && detail && detail.code === 'ambiguous_symbol') {
        return { text: 'This symbol is on more than one market. Open it from its category.', hideLens: false };
    }
    if (result && result.status === 0 && typeof result.error === 'string') return { text: result.error, hideLens: false };
    if (result && (result.status === 400 || result.status === 404) && typeof detail === 'string') return { text: detail, hideLens: false };
    return { text: 'The lens view is unavailable.', hideLens: false };
}

/** A fact's as_of: a date ("2026-12-04") stays a date, a time is shown in local time. */
export function asOfText(value) {
    if (typeof value !== 'string') return null;
    const date = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
    if (!date) return localTimeText(value);
    const day = new Date(Number(date[1]), Number(date[2]) - 1, Number(date[3]));
    return Number.isNaN(day.getTime()) ? null : day.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
}

// ---------- Freshness on older endpoints (REQ-47 part 5) ----------

export const PRICE_TIME_NOT_AVAILABLE = 'Price time not available';

/**
 * The time and freshness line for a price from any endpoint. Older endpoints
 * may send only updated_at, or neither; nothing is assumed in their place.
 */
export function priceTimeText(record) {
    if (!record || typeof record !== 'object') return PRICE_TIME_NOT_AVAILABLE;
    const asOf = typeof record.as_of === 'string' ? record.as_of : (typeof record.updated_at === 'string' ? record.updated_at : null);
    const parts = [freshnessLabel(record.freshness), asOf ? localTimeText(asOf) : null].filter(Boolean);
    return parts.length > 0 ? parts.join(' · ') : PRICE_TIME_NOT_AVAILABLE;
}

/** The one data-source line for the footer and the account sheet. */
export const DATA_NOTICE = 'Prices come from third-party public sources and may be delayed. Not investment advice.';

// ---------- Category-aware legacy routes (API_CONTRACT §8.5, REQ-47 amended) ----------

/** Path for /api/live-price, /api/chart or /api/ai/analyze: symbol encoded, category always sent. */
export function instrumentPath(route, symbol, category, period = null) {
    if (typeof symbol !== 'string' || symbol === '') return null;
    const parts = [route, encodeURIComponent(symbol)];
    if (period) parts.push(encodeURIComponent(period));
    const query = isCategory(category) ? `?category=${encodeURIComponent(category)}` : '';
    return `${parts.join('/')}${query}`;
}

/** Chart periods with their labels; crypto and gold store daily bars only (§8.5). */
const CHART_PERIODS = Object.freeze([
    { value: '1d', label: '1 Day', intraday: true },
    { value: '1mo', label: '1 Month', intraday: false },
    { value: '1y', label: '1 Year', intraday: false },
    { value: '5y', label: '5 Years', intraday: false },
]);
const DAILY_ONLY = new Set(['crypto', 'gold_tr']);
export const DEFAULT_CHART_PERIOD = '1y';

export function chartPeriodsFor(category) {
    return DAILY_ONLY.has(category) ? CHART_PERIODS.filter((p) => !p.intraday) : [...CHART_PERIODS];
}

/** The analysis panel: BIST 100, S&P 500 and commodities only (§8.5). */
const ANALYSIS_CATEGORIES = new Set(['bist100', 'sp500', 'commodity']);
export function analysisAvailable(category) {
    return ANALYSIS_CATEGORIES.has(category);
}

function errorCode(detail) {
    if (detail && typeof detail === 'object') {
        if (typeof detail.code === 'string') return detail.code;
        if (detail.detail && typeof detail.detail === 'object' && typeof detail.detail.code === 'string') return detail.detail.code;
    }
    return null;
}

export const NO_HISTORY_TEXT = 'No price history yet for this period';
export const GOLD_HISTORY_TEXT = 'History builds up daily after launch';

/** The empty chart: gold is recorded daily from launch, so it says so. */
export function noHistoryText(category) {
    return category === 'gold_tr' ? GOLD_HISTORY_TEXT : NO_HISTORY_TEXT;
}

/** Text for a failed chart request; never the server's raw text. */
export function chartErrorText(status, detail, category = null) {
    const code = errorCode(detail);
    if (status === 422 && code === 'intraday_not_available') return 'Only daily periods are available for this instrument.';
    if (status === 404) return noHistoryText(category);
    if (status === 409 || code === 'ambiguous_symbol') return 'This symbol is listed in more than one market, so the chart could not be chosen.';
    return 'Chart data is not available for this period.';
}

/** Text for a failed analysis request. `hide` is true when analysis does not apply. */
export function analysisErrorText(status, detail) {
    const code = errorCode(detail);
    if (status === 422 && code === 'analysis_not_available') return { text: 'Analysis is not available for this instrument.', hide: true };
    if (status === 409 || code === 'ambiguous_symbol') return { text: 'This symbol is listed in more than one market, so it could not be analysed.', hide: false };
    if (status === 404) return { text: 'This instrument was not found.', hide: false };
    return { text: 'Wolfee AI could not answer just now. Close this panel and try again in a moment.', hide: false };
}

// ---------- Share cards (BIST 100 and S&P 500) ----------

const CARD_CATEGORIES = new Set(['bist100', 'sp500']);

/** Shares are shown as the card grid; gold, commodities and crypto as rows. */
export function usesCards(category) {
    return CARD_CATEGORIES.has(category);
}

/** A volume as the old cards showed it: 20.62M, 1.5K; "Not available" when missing. */
export function compactCountText(value) {
    const number = typeof value === 'string' && /^-?\d+(\.\d+)?$/.test(value.trim()) ? Number(value) : null;
    if (number === null || !Number.isFinite(number)) return NOT_AVAILABLE;
    const abs = Math.abs(number);
    if (abs >= 1e9) return `${(number / 1e9).toFixed(2)}B`;
    if (abs >= 1e6) return `${(number / 1e6).toFixed(2)}M`;
    if (abs >= 1e3) return `${(number / 1e3).toFixed(1)}K`;
    return String(Math.round(number));
}

const TREND_TEXT = Object.freeze({ up: 'Up today', down: 'Down today', flat: 'Unchanged today' });

/** The card's Trend cell, from the day's change. */
export function trendText(changePct) {
    const { direction } = changeText(changePct);
    return direction ? { text: TREND_TEXT[direction], direction } : { text: NOT_AVAILABLE, direction: null };
}
