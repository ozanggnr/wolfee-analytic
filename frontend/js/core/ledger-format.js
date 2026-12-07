/**
 * Display helpers for the Portfolio page (REQ-32, API_CONTRACT §5).
 *
 * The API sends money, quantities, rates and weights as decimal strings. The
 * frontend does no portfolio arithmetic (TEAM_STRUCTURE H10, API_CONTRACT §7):
 * these functions only round and group the text for display, exactly, with
 * BigInt and string operations, never with binary floats.
 */

import { NOT_AVAILABLE } from './market-fields.js?v=16.8';
import { isValidSymbol } from './safe-html.js?v=16.8';

const DECIMAL = /^(-?)(\d+)(?:\.(\d+))?$/;
const UNSIGNED_DECIMAL_INPUT = /^\d+(?:\.\d+)?$/;
const CURRENCY = /^(?:[A-Za-z]{3}|USDT)$/i;
const PRICE_MAX_PLACES = 12;
const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;
const NOTE_MAX_LENGTH = 500;
const CURRENCY_SYMBOLS = { TRY: '₺' };

/**
 * Rounds a decimal string to `places` decimals, half away from zero.
 *
 * @param {unknown} value e.g. "1234.565000"
 * @param {number} places
 * @returns {string | null} e.g. "1234.57"; null when value is not a decimal string
 */
export function roundDecimalString(value, places) {
    if (typeof value !== 'string') return null;
    const match = DECIMAL.exec(value.trim());
    if (!match) return null;

    const [, sign, whole, fraction = ''] = match;
    const kept = fraction.slice(0, places).padEnd(places, '0');
    let scaled = BigInt(whole + kept);
    if ((fraction[places] || '0') >= '5') scaled += 1n;

    const digits = scaled.toString().padStart(places + 1, '0');
    const integerPart = places === 0 ? digits : digits.slice(0, -places);
    const decimals = places === 0 ? '' : `.${digits.slice(-places)}`;
    const negative = sign === '-' && scaled !== 0n;
    return `${negative ? '-' : ''}${integerPart}${decimals}`;
}

function groupThousands(integerDigits) {
    return integerDigits.replace(/\B(?=(\d{3})+(?!\d))/g, ',');
}

function groupDecimalText(text) {
    const negative = text.startsWith('-');
    const [whole, fraction] = (negative ? text.slice(1) : text).split('.');
    return `${negative ? '-' : ''}${groupThousands(whole)}${fraction !== undefined ? `.${fraction}` : ''}`;
}

/**
 * @param {unknown} value decimal string
 * @param {number} places
 * @returns {string | null} rounded and grouped, e.g. "1,234,567.89"
 */
export function formatDecimal(value, places) {
    const rounded = roundDecimalString(value, places);
    return rounded === null ? null : groupDecimalText(rounded);
}

/**
 * @param {unknown} value money as a decimal string, or null
 * @param {string} currency ISO 4217 code
 * @returns {string} e.g. "1,500.00 ₺"; NOT_AVAILABLE when the value is missing
 */
export function formatMoney(value, currency, places = 2) {
    const text = formatDecimal(value, places);
    if (text === null) return NOT_AVAILABLE;
    return `${text} ${CURRENCY_SYMBOLS[currency] || currency || ''}`.trim();
}

/** A quantity without trailing zeros, e.g. "1,250.5". */
export function formatQuantity(value) {
    if (typeof value !== 'string' || !DECIMAL.test(value.trim())) return NOT_AVAILABLE;
    const trimmed = value.trim().replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '');
    return groupDecimalText(trimmed);
}

/**
 * A ratio ("0.2500000000") as a percentage ("25.00%"): the decimal point is
 * moved two places as text, then rounded for display.
 */
export function formatRatioAsPercent(value, places = 2) {
    if (typeof value !== 'string') return NOT_AVAILABLE;
    const match = DECIMAL.exec(value.trim());
    if (!match) return NOT_AVAILABLE;
    const [, sign, whole, fraction = ''] = match;
    const shiftedWhole = `${whole}${fraction.slice(0, 2).padEnd(2, '0')}`.replace(/^0+(?=\d)/, '');
    const shiftedFraction = fraction.slice(2);
    const text = formatDecimal(`${sign}${shiftedWhole}${shiftedFraction ? `.${shiftedFraction}` : ''}`, places);
    return `${text}%`;
}

/**
 * @param {unknown} value decimal string
 * @returns {1 | -1 | 0 | null} the sign read from the text; null when not a decimal
 */
export function decimalSign(value) {
    if (typeof value !== 'string' || !DECIMAL.test(value.trim())) return null;
    const text = value.trim();
    if (!/[1-9]/.test(text)) return 0;
    return text.startsWith('-') ? -1 : 1;
}

/**
 * @param {{ is_complete?: boolean, unvalued_symbols?: string[] } | null} header
 *   AnalyticsHeader of holdings or performance
 * @returns {string | null} e.g. "Partial total, 2 positions not valued"; null when complete
 */
export function partialTotalText(header) {
    if (!header || header.is_complete !== false) return null;
    const count = Array.isArray(header.unvalued_symbols) ? header.unvalued_symbols.length : 0;
    return `Partial total, ${count} ${count === 1 ? 'position' : 'positions'} not valued`;
}

const UNAVAILABLE_REASONS = {
    missing_fx_rate: 'No exchange rate to TRY',
    missing_quote: 'No price yet',
    quote_currency_mismatch: 'Price is in another currency',
    quote_symbol_mismatch: 'Price is for another symbol',
    invalid_quote_price: 'Price is not usable',
};

/** Why a position has no value; the value itself is shown as NOT_AVAILABLE. */
export function unavailableReasonText(reason) {
    if (typeof reason !== 'string' || reason === '') return null;
    return UNAVAILABLE_REASONS[reason] || 'Could not be valued';
}

const FRESHNESS = { realtime: 'Real-time', delayed: 'Delayed', end_of_day: 'End of day', stale: 'Stale' };

export function freshnessText(freshness) {
    return FRESHNESS[freshness] || null;
}

// ---------- Transactions ----------

export const TRANSACTION_TYPES = ['BUY', 'SELL', 'DIVIDEND', 'SPLIT', 'FEE', 'DEPOSIT', 'WITHDRAWAL'];

const PRICED = { symbol: 'required', exchange: 'optional', quantity: 'required', price: 'required', fee: 'optional', currency: 'hidden', fx_rate_to_base: 'optional' };
const FIELD_RULES = {
    BUY: PRICED,
    SELL: PRICED,
    DIVIDEND: PRICED,
    SPLIT: { symbol: 'required', exchange: 'optional', quantity: 'required', price: 'hidden', fee: 'hidden', currency: 'hidden', fx_rate_to_base: 'hidden' },
    FEE: { symbol: 'optional', exchange: 'optional', quantity: 'hidden', price: 'hidden', fee: 'required', currency: 'optional', fx_rate_to_base: 'optional' },
    DEPOSIT: { symbol: 'hidden', exchange: 'hidden', quantity: 'required', price: 'hidden', fee: 'hidden', currency: 'required', fx_rate_to_base: 'optional' },
    WITHDRAWAL: { symbol: 'hidden', exchange: 'hidden', quantity: 'required', price: 'hidden', fee: 'hidden', currency: 'required', fx_rate_to_base: 'optional' },
};

// ---------- Markets and units (REQ-47 part 3, API_CONTRACT §8.4) ----------

/** The market a symbol is on; it settles a symbol listed in two (GRAM: crypto and gold). */
export const MARKET_EXCHANGES = Object.freeze([
    { value: '', label: 'Find by symbol' },
    { value: 'BIST', label: 'BIST' },
    { value: 'US', label: 'US (S&P 500)' },
    { value: 'CMDTY', label: 'Commodities' },
    { value: 'CRYPTO', label: 'Crypto' },
    { value: 'TR_GOLD', label: 'Turkish gold' },
]);
const EXCHANGE_VALUES = new Set(MARKET_EXCHANGES.map((m) => m.value).filter(Boolean));
const CATEGORY_EXCHANGES = Object.freeze({ bist100: 'BIST', sp500: 'US', commodity: 'CMDTY', crypto: 'CRYPTO', gold_tr: 'TR_GOLD' });
const NO_INCOME_EXCHANGES = new Set(['CRYPTO', 'TR_GOLD']);
const INCOME_TYPES = new Set(['DIVIDEND', 'SPLIT']);
const CRYPTO_ONLY_CURRENCY = 'USDT';

export function exchangeForCategory(category) {
    return CATEGORY_EXCHANGES[category] || null;
}

/** Dividends and splits are not recorded for crypto and gold (§8.4). */
export function incomeAllowed(exchange) {
    return !NO_INCOME_EXCHANGES.has(exchange);
}

/** Quantity rules per unit on BUY and SELL; share and unit follow the general rules. */
const QUANTITY_RULES = Object.freeze({
    piece: { places: 0, message: 'Gold coins are recorded in whole pieces.' },
    gram: { places: 3, message: 'Grams take at most 3 decimals.' },
    troy_oz: { places: 8, message: 'Troy ounces take at most 8 decimals.' },
    coin: { places: 8, message: 'Coins take at most 8 decimals.' },
});

function decimalPlaces(text) {
    const fraction = text.split('.')[1] || '';
    return fraction.replace(/0+$/, '').length;
}

const UNIT_WORDS = Object.freeze({
    gram: ['gram', 'grams'], piece: ['piece', 'pieces'], coin: ['coin', 'coins'],
    share: ['share', 'shares'], unit: ['unit', 'units'], troy_oz: ['troy oz', 'troy oz'],
});

/** The unit after a holding's quantity: "grams", "pieces"; null when unknown. */
export function quantityUnitText(quantity, unit) {
    const words = UNIT_WORDS[unit];
    if (!words) return null;
    const one = typeof quantity === 'string' && /^1(?:\.0*)?$/.test(quantity.trim());
    return one ? words[0] : words[1];
}

const PRICE_BASIS = Object.freeze({ buy: 'Dealer buy price', last: 'Last price' });

export function priceBasisText(basis) {
    return PRICE_BASIS[basis] || null;
}

/**
 * The form field a ledger 422 message is about. The ledger sends these rules
 * as one text detail (services/transaction_service.py), so they are placed by
 * their wording; a message that names no field stays a form-level alert.
 */
const MESSAGE_FIELDS = [
    [/several exchanges|specify exchange/i, 'exchange'],
    [/unknown instrument/i, 'symbol'],
    [/whole pieces|quantities in|quantity/i, 'quantity'],
    [/is not recorded for/i, 'type'],
    [/fx_rate_to_base/i, 'fx_rate_to_base'],
    [/only accepted for crypto|trades in .*, not|currency/i, 'currency'],
    [/\bprice\b/i, 'price'],
];

export function ledgerMessageField(message) {
    if (typeof message !== 'string') return null;
    const match = MESSAGE_FIELDS.find(([pattern]) => pattern.test(message));
    return match ? match[1] : null;
}

/** Field label for `quantity`, which means something different per type. */
export const QUANTITY_LABELS = {
    BUY: 'Quantity', SELL: 'Quantity', DIVIDEND: 'Shares held',
    SPLIT: 'New units per old unit', DEPOSIT: 'Amount', WITHDRAWAL: 'Amount',
};

/**
 * @param {string} type one of TRANSACTION_TYPES
 * @returns {Record<'symbol'|'quantity'|'price'|'fee'|'currency'|'fx_rate_to_base', 'required'|'optional'|'hidden'>}
 */
export function transactionFieldsForType(type) {
    return { ...(FIELD_RULES[type] || FIELD_RULES.BUY) };
}

function readDecimal(raw, field, errors, { required, positive }) {
    const text = typeof raw === 'string' ? raw.trim() : '';
    if (text === '') {
        if (required) errors[field] = 'Required.';
        return undefined;
    }
    if (/^\d+,\d+$/.test(text)) {
        errors[field] = 'Use a point as the decimal separator, for example 320.25.';
        return undefined;
    }
    if (!UNSIGNED_DECIMAL_INPUT.test(text)) {
        errors[field] = 'Enter a number, for example 10 or 320.25.';
        return undefined;
    }
    if (positive && decimalSign(text) !== 1) {
        errors[field] = 'Must be greater than zero.';
        return undefined;
    }
    return text;
}

/**
 * Builds a TransactionCreate body from form values. Amounts stay strings, so
 * no binary rounding enters the ledger. Only the fields of the type are sent.
 *
 * @param {Record<string, string | undefined>} values raw form values
 * @returns {{ body: Record<string, string> | null, errors: Record<string, string> }}
 */
export function buildTransactionBody(values) {
    const errors = {};
    const type = TRANSACTION_TYPES.includes(values.type) ? values.type : null;
    if (type === null) return { body: null, errors: { type: 'Choose a transaction type.' } };

    const rules = FIELD_RULES[type];
    const body = { type };

    if (rules.symbol !== 'hidden') {
        const symbol = (values.symbol || '').trim().toUpperCase();
        if (symbol === '') {
            if (rules.symbol === 'required') errors.symbol = 'Required.';
        } else if (!isValidSymbol(symbol)) {
            errors.symbol = 'Enter a ticker, for example THYAO or AAPL.';
        } else {
            body.symbol = symbol;
        }
    }

    let exchange = '';
    if (rules.exchange !== 'hidden') {
        exchange = (values.exchange || '').trim().toUpperCase();
        if (exchange !== '' && !EXCHANGE_VALUES.has(exchange)) {
            errors.exchange = 'Choose a market from the list.';
            exchange = '';
        } else if (exchange !== '' && body.symbol) {
            body.exchange = exchange;
        }
    }
    if (INCOME_TYPES.has(type) && !incomeAllowed(exchange)) {
        errors.type = 'Dividends and splits are not recorded for crypto or gold.';
    }

    const quantity = rules.quantity === 'hidden' ? undefined
        : readDecimal(values.quantity, 'quantity', errors, { required: true, positive: true });
    if (quantity !== undefined) {
        const unitRule = (type === 'BUY' || type === 'SELL') ? QUANTITY_RULES[values.quantity_unit] : null;
        if (unitRule && decimalPlaces(quantity) > unitRule.places) errors.quantity = unitRule.message;
        else body.quantity = quantity;
    }

    const price = rules.price === 'hidden' ? undefined
        : readDecimal(values.price, 'price', errors, { required: rules.price === 'required', positive: false });
    if (price !== undefined) {
        if (decimalPlaces(price) > PRICE_MAX_PLACES) errors.price = `At most ${PRICE_MAX_PLACES} decimals.`;
        else body.price = price;
    }

    const fee = rules.fee === 'hidden' ? undefined
        : readDecimal(values.fee, 'fee', errors, { required: rules.fee === 'required', positive: rules.fee === 'required' });
    if (fee !== undefined) body.fee = fee;

    if (rules.currency !== 'hidden') {
        const currency = (values.currency || '').trim().toUpperCase();
        const needed = rules.currency === 'required' || !body.symbol;
        if (currency === '') {
            if (needed) errors.currency = 'Required without a symbol.';
        } else if (!CURRENCY.test(currency)) {
            errors.currency = 'Use a three-letter code, for example TRY or USD, or USDT for crypto.';
        } else if (currency === CRYPTO_ONLY_CURRENCY && exchange !== '' && exchange !== 'CRYPTO') {
            errors.currency = 'USDT is accepted for crypto only.';
        } else {
            body.currency = currency;
        }
    }

    const fxRate = rules.fx_rate_to_base === 'hidden' ? undefined
        : readDecimal(values.fx_rate_to_base, 'fx_rate_to_base', errors, { required: false, positive: true });
    if (fxRate !== undefined) body.fx_rate_to_base = fxRate;

    const tradeDate = (values.trade_date || '').trim();
    if (!ISO_DATE.test(tradeDate)) errors.trade_date = 'Required.';
    else body.trade_date = tradeDate;

    const note = (values.note || '').trim();
    if (note.length > NOTE_MAX_LENGTH) errors.note = `At most ${NOTE_MAX_LENGTH} characters.`;
    else if (note !== '') body.note = note;

    return Object.keys(errors).length > 0 ? { body: null, errors } : { body, errors };
}
