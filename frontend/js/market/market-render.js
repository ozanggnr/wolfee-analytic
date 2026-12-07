/**
 * DOM builders for the market sidebar and category views (REQ-47).
 * Every value from the API is set with textContent, never as HTML.
 */

import {
    categoryName, countLabel, updatedText, priceText, changeText, freshnessLine, unlistedText,
    unitPhrase, cryptoBasisText, cryptoQuote, NOT_AVAILABLE, compactCountText, trendText, asOfText,
} from '../core/market-format.js?v=16.7';
import { roundDecimalString } from '../core/ledger-format.js?v=16.7';

/** An element with a class and, optionally, its text. */
export function el(tag, className = '', text = null) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== null && text !== undefined) node.textContent = String(text);
    return node;
}

/** A value that may be NOT_AVAILABLE, set in the text face when it is. */
export function valueEl(tag, className, text) {
    const node = el(tag, className, text);
    if (text === NOT_AVAILABLE) node.classList.add('not-available');
    return node;
}

export function changeBadge(value, prefix = '') {
    const change = changeText(value);
    const badge = valueEl('span', 'price-change', change.direction === null ? change.text : `${prefix}${change.text}`);
    if (change.direction === 'up') badge.classList.add('is-gain');
    if (change.direction === 'down') badge.classList.add('is-loss');
    return badge;
}

/** One sidebar entry: name, instrument count and the category's last update. */
export function categoryEntry(entry, active) {
    const li = el('li');
    const button = el('button', 'category-item');
    button.type = 'button';
    button.dataset.category = entry.category;
    if (active) button.setAttribute('aria-current', 'page');
    button.append(el('span', 'category-name', categoryName(entry.category) || entry.label || entry.category));
    if (entry.loading) {
        button.append(el('span', 'skeleton-line w-60'));
    } else {
        button.append(
            el('span', 'category-count', countLabel(entry.count)),
            el('span', 'category-updated', updatedText(entry.as_of)),
        );
    }
    li.append(button);
    return li;
}

export function unlistedBadge(item) {
    return el('span', 'badge unlisted-badge', unlistedText(item.category));
}

/** A search result: symbol, name, category, price, change and time. */
export function searchResult(item) {
    const li = el('li');
    const button = el('button', 'search-result-item market-result');
    button.type = 'button';
    button.dataset.symbol = item.symbol;
    button.dataset.category = item.category;

    const main = el('span', 'result-main');
    main.append(el('span', 'result-symbol', item.symbol), el('span', 'result-name', item.name || item.symbol));
    const where = el('span', 'result-category', categoryName(item.category) || NOT_AVAILABLE);
    main.append(where);
    if (item.listed === false) main.append(unlistedBadge(item));

    const quote = quoteFor(item);
    quote.classList.add('result-quote');
    quote.append(el('span', 'result-time', freshnessLine(item.as_of, item.freshness)));
    button.append(main, quote);
    li.append(button);
    return li;
}

/** A status line in a list: loading, empty or an error from the API (as text). */
export function listMessage(text, { error = false } = {}) {
    const p = el('p', error ? 'grid-message inline-error' : 'grid-message', text);
    p.setAttribute('role', error ? 'alert' : 'status');
    return p;
}

export function skeletonRows(count) {
    const fragment = document.createDocumentFragment();
    for (let i = 0; i < count; i += 1) {
        const row = el('li', 'market-row skeleton-row');
        row.setAttribute('aria-hidden', 'true');
        row.append(el('span', 'skeleton-line w-25'), el('span', 'skeleton-line w-40'), el('span', 'skeleton-line w-25'));
        fragment.append(row);
    }
    return fragment;
}

/** Equity and commodity rows: last price and the day's change. */
function equityQuote(item) {
    const quote = el('span', 'mr-quote');
    quote.append(valueEl('span', 'mr-price', priceText(item.price, item.currency)), changeBadge(item.change_pct));
    return quote;
}

/** Gold: the dealer's buy and sell prices with the unit they are quoted per. */
function goldQuote(item) {
    const gold = item.gold || {};
    const currency = gold.currency || item.currency;
    const quote = el('span', 'mr-quote');
    const buy = el('span', 'mr-pair');
    buy.append(el('span', 'mr-pair-label', 'Buy'), valueEl('span', 'mr-price', priceText(gold.buy ?? null, currency)));
    const sell = el('span', 'mr-pair');
    sell.append(el('span', 'mr-pair-label', 'Sell'), valueEl('span', 'mr-price', priceText(gold.sell ?? item.price, currency)));
    const unit = unitPhrase(gold.unit || item.quantity_unit);
    quote.append(buy, sell);
    if (unit) quote.append(el('span', 'mr-unit', unit));
    quote.append(changeBadge(gold.change_pct ?? item.change_pct));
    return quote;
}

/** Crypto: USDT (or the USD fallback), TRY with its basis, and the rolling 24h change. */
function cryptoQuoteEl(item) {
    const crypto = item.crypto || {};
    const lead = cryptoQuote(item);
    const quote = el('span', 'mr-quote');
    quote.append(valueEl('span', 'mr-price', priceText(lead.value, lead.currency)));
    const tryPrice = el('span', 'mr-pair');
    tryPrice.append(valueEl('span', 'mr-price mr-secondary', priceText(crypto.price_try ?? null, 'TRY')));
    quote.append(tryPrice);
    const basis = cryptoBasisText(crypto.try_basis);
    if (basis) quote.append(el('span', 'mr-unit', basis));
    quote.append(changeBadge(item.change_pct, '24h '));
    return quote;
}

export function quoteFor(item) {
    if (item.category === 'gold_tr') return goldQuote(item);
    if (item.category === 'crypto') return cryptoQuoteEl(item);
    return equityQuote(item);
}

function cardStat(label, valueNode) {
    const cell = el('span', 'stat-item');
    cell.append(el('span', 'stat-label', label), valueNode);
    return cell;
}

/**
 * A share card (BIST 100, S&P 500): the pre-REQ-47 card in the design system.
 * Symbol, name, price, change and time; then Volume, RSI and Trend; then the
 * descriptive label when there is one. A button, so the list's click handler
 * opens the sheet. Every value is set as text.
 */
export function marketCard(item) {
    const li = el('li', 'market-card');
    const card = el('button', 'stock-card');
    card.type = 'button';
    card.dataset.symbol = item.symbol;
    card.dataset.category = item.category;
    const equity = item.equity || {};

    const header = el('span', 'stock-header');
    const identity = el('span', 'symbol-group');
    identity.append(el('span', 'stock-symbol', item.symbol), el('span', 'stock-name', item.name || item.symbol));
    if (item.listed === false) identity.append(unlistedBadge(item));
    const quote = el('span', 'stock-quote');
    quote.append(valueEl('span', 'stock-price', priceText(item.price, item.currency)), changeBadge(item.change_pct),
        el('span', 'price-time', freshnessLine(item.as_of, item.freshness)));
    header.append(identity, quote);

    const rsi = roundDecimalString(typeof equity.rsi === 'string' ? equity.rsi : null, 1);
    const rsiValue = valueEl('span', 'stat-value', rsi === null ? NOT_AVAILABLE : rsi);
    const rsiDate = rsi === null ? null : asOfText(equity.indicators_as_of ?? null);
    if (rsiDate) rsiValue.append(el('small', 'indicator-asof', `as of ${rsiDate}`));
    const trend = trendText(item.change_pct);
    const trendValue = valueEl('span', 'stat-value', trend.text);
    if (trend.direction === 'up') trendValue.classList.add('is-gain');
    if (trend.direction === 'down') trendValue.classList.add('is-loss');

    const stats = el('span', 'stats-grid');
    stats.append(
        cardStat('Volume', valueEl('span', 'stat-value is-number', compactCountText(equity.volume ?? null))),
        cardStat('RSI', rsiValue),
        cardStat('Trend', trendValue),
    );
    card.append(header, stats);
    if (typeof equity.prediction === 'string' && equity.prediction !== '') card.append(el('span', 'signal-chip', equity.prediction));
    li.append(card);
    return li;
}

export function skeletonCards(count) {
    const fragment = document.createDocumentFragment();
    for (let i = 0; i < count; i += 1) {
        const card = el('li', 'market-card stock-card skeleton-card');
        card.setAttribute('aria-hidden', 'true');
        card.append(el('span', 'skeleton-line w-25 tall'), el('span', 'skeleton-line w-60'), el('span', 'skeleton-line w-40'));
        fragment.append(card);
    }
    return fragment;
}

/** A row of a category list or search: identity, prices, change and time. */
export function marketRow(item) {
    const li = el('li', 'market-row');
    const button = el('button', 'market-row-btn');
    button.type = 'button';
    button.dataset.symbol = item.symbol;
    button.dataset.category = item.category;

    const id = el('span', 'mr-id');
    id.append(el('span', 'mr-symbol', item.symbol), el('span', 'mr-name', item.name || item.symbol));
    if (item.listed === false) id.append(unlistedBadge(item));

    button.append(id, quoteFor(item), el('span', 'mr-time', freshnessLine(item.as_of, item.freshness)));
    li.append(button);
    return li;
}
