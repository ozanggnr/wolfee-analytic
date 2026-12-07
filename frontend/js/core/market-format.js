/**
 * Display rules for the market categories (REQ-47, API_CONTRACT §8.1).
 *
 * Prices arrive as decimal strings. They are shown as returned: the digits are
 * only grouped and trailing zeros past two decimals dropped, never rounded or
 * converted to binary floats. A change percent is rounded to 2 decimals for
 * display (REQ-34 d), as text.
 */

import { NOT_AVAILABLE } from './market-fields.js';
import { roundDecimalString } from './ledger-format.js';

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

export const SIDEBAR_STORAGE_KEY = 'wolfee_sidebar_open';

/** The remembered open/closed state: open unless "0" was stored. */
export function sidebarOpenFromStorage(stored) {
    return stored !== '0';
}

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

/** Categories the watchlist API can hold (API_CONTRACT §2.8: BIST, US, commodities). */
const WATCHLIST_CATEGORIES = new Set(['bist100', 'sp500', 'commodity']);

export function watchlistSupported(category) {
    return WATCHLIST_CATEGORIES.has(category);
}

/**
 * The symbol for the legacy chart endpoint, or null when it has no source for
 * the instrument. /api/chart appends ".IS" to a symbol it does not know as
 * global, so only BIST and the "=F" commodity symbols reach the right series.
 */
export function chartSymbolFor(item) {
    if (!item || typeof item.symbol !== 'string') return null;
    if (item.category === 'bist100') return item.symbol;
    if (item.category === 'commodity' && item.symbol.includes('=')) return item.symbol;
    return null;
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
