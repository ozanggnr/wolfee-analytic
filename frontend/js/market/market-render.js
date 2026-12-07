/**
 * DOM builders for the market sidebar and category views (REQ-47).
 * Every value from the API is set with textContent, never as HTML.
 */

import {
    categoryName, countLabel, updatedText, priceText, changeText, freshnessLine, unlistedText,
    NOT_AVAILABLE,
} from '../core/market-format.js?v=16.4';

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

    const quote = el('span', 'result-quote');
    quote.append(
        valueEl('span', 'result-price', priceText(item.price, item.currency)),
        changeBadge(item.change_pct),
        el('span', 'result-time', freshnessLine(item.as_of, item.freshness)),
    );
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

/** A row of a category list: identity, price, change and time. */
export function marketRow(item) {
    const li = el('li', 'market-row');
    const button = el('button', 'market-row-btn');
    button.type = 'button';
    button.dataset.symbol = item.symbol;
    button.dataset.category = item.category;

    const id = el('span', 'mr-id');
    id.append(el('span', 'mr-symbol', item.symbol), el('span', 'mr-name', item.name || item.symbol));
    if (item.listed === false) id.append(unlistedBadge(item));

    const quote = el('span', 'mr-quote');
    quote.append(valueEl('span', 'mr-price', priceText(item.price, item.currency)), changeBadge(item.change_pct));

    button.append(id, quote, el('span', 'mr-time', freshnessLine(item.as_of, item.freshness)));
    li.append(button);
    return li;
}
