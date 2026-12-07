/**
 * The instrument sheet for a market-list item (REQ-47). The sheet frame is the
 * existing stock modal (ui.js openModal); this module fills its key figures
 * from the MarketItem, as text.
 */

import { chartSymbolFor, watchlistSupported, priceText, freshnessLine } from '../core/market-format.js?v=16.4';
import { el, valueEl, changeBadge, unlistedBadge } from './market-render.js?v=16.4';

function figure(label, valueNode) {
    const item = el('div', 'ds-item');
    item.append(el('span', 'ds-label', label), valueNode);
    return item;
}

function figuresFor(item) {
    return [
        figure('Price', valueEl('span', 'ds-val', priceText(item.price, item.currency))),
        figure('Change', changeBadge(item.change_pct)),
        figure('Price time', el('span', 'ds-val ds-time', freshnessLine(item.as_of, item.freshness))),
    ];
}

function figuresContainer() {
    let box = document.getElementById('asset-figures');
    if (box) return box;
    box = el('div', 'asset-figures');
    box.id = 'asset-figures';
    const legacy = document.querySelector('#stock-modal .detailed-stats-grid');
    if (legacy) legacy.before(box);
    return box;
}

export function openAsset(item) {
    if (!item || typeof window.openModal !== 'function') return;
    const stock = { symbol: item.symbol, name: item.name, currency: item.currency, price: item.price, change_pct: item.change_pct };
    window.openModal(stock, {
        market: true,
        chartSymbol: chartSymbolFor(item),
        analyze: item.category === 'bist100',
    });

    const box = figuresContainer();
    const grid = el('div', 'detailed-stats-grid asset-stats');
    grid.append(...figuresFor(item));
    box.replaceChildren();
    if (item.listed === false) box.append(unlistedBadge(item));
    box.append(grid);
    box.hidden = false;

    const watch = document.getElementById('btn-portfolio-action');
    if (watch) watch.hidden = !watchlistSupported(item.category);
}

/** A legacy instrument (opportunities, watchlist) uses the old figures. */
export function hideAssetFigures() {
    const box = document.getElementById('asset-figures');
    if (box) box.hidden = true;
}
