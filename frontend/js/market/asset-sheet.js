/**
 * The instrument sheet for a market-list item (REQ-47). The sheet frame is the
 * existing stock modal (ui.js openModal); this module fills its key figures
 * from the MarketItem, as text.
 */

import {
    watchlistSupported, priceText, freshnessLine, countText, unitPhrase,
    cryptoBasisText, cryptoQuote, localTimeText, NOT_AVAILABLE,
} from '../core/market-format.js?v=16.6';
import { formatDecimal } from '../core/ledger-format.js?v=16.6';
import { el, valueEl, changeBadge, unlistedBadge } from './market-render.js?v=16.6';
import { renderLensSection } from './lens-section.js?v=16.6';
import { getLivePrice } from './market-api.js?v=16.6';

let openKey = null;   // "category:symbol" of the item the sheet shows

function figure(label, valueNode) {
    const item = el('div', 'ds-item');
    item.append(el('span', 'ds-label', label), valueNode);
    return item;
}

function text(label, value, className = 'ds-val') {
    return figure(label, valueEl('span', className, value));
}

function rounded(value, places, suffix = '') {
    const textValue = formatDecimal(value, places);
    return textValue === null ? NOT_AVAILABLE : `${textValue}${suffix}`;
}

function volatilityText(equity) {
    const parts = [];
    if (typeof equity.volatility === 'string' && equity.volatility !== '') parts.push(equity.volatility);
    const pct = formatDecimal(equity.volatility_pct, 1);
    if (pct !== null) parts.push(`${pct}%`);
    return parts.length > 0 ? parts.join(' · ') : NOT_AVAILABLE;
}

function equityFigures(item) {
    const e = item.equity || {};
    const c = item.currency;
    return [
        text('Price', priceText(item.price, c)),
        figure('Change', changeBadge(item.change_pct)),
        text('Open', priceText(e.open ?? null, c)),
        text('Previous close', priceText(e.previous_close ?? null, c)),
        text('Day low', priceText(e.day_low ?? null, c)),
        text('Day high', priceText(e.day_high ?? null, c)),
        text('Volume', countText(e.volume ?? null)),
        text('RSI (14)', rounded(e.rsi ?? null, 1)),
        text('MA 20', rounded(e.ma_20 ?? null, 2, c ? ` ${c}` : '')),
        text('Volatility', volatilityText(e)),
        text('Indicators as of', localTimeText(e.indicators_as_of ?? null) || NOT_AVAILABLE, 'ds-val ds-time'),
    ];
}

function goldFigures(item) {
    const g = item.gold || {};
    const c = g.currency || item.currency;
    return [
        text('Buy price', priceText(g.buy ?? null, c)),
        text('Sell price', priceText(g.sell ?? item.price, c)),
        text('Quoted', unitPhrase(g.unit || item.quantity_unit) || NOT_AVAILABLE, 'ds-val ds-time'),
        figure('Change', changeBadge(g.change_pct ?? item.change_pct)),
    ];
}

function cryptoFigures(item) {
    const k = item.crypto || {};
    const lead = cryptoQuote(item);
    return [
        text(`Price (${lead.currency || 'quote'})`, priceText(lead.value, lead.currency)),
        text('Price in TRY', priceText(k.price_try ?? null, 'TRY')),
        text('TRY price basis', cryptoBasisText(k.try_basis) || NOT_AVAILABLE, 'ds-val ds-time'),
        figure('Change, rolling 24h', changeBadge(item.change_pct)),
        text('24h low', priceText(k.low_24h ?? null, lead.currency)),
        text('24h high', priceText(k.high_24h ?? null, lead.currency)),
        text('24h volume', countText(k.volume_24h ?? null)),
    ];
}

function figuresFor(item) {
    const byCategory = item.category === 'gold_tr' ? goldFigures(item)
        : item.category === 'crypto' ? cryptoFigures(item) : equityFigures(item);
    return [...byCategory, text('Price time', freshnessLine(item.as_of, item.freshness), 'ds-val ds-time')];
}

function drawFigures(item) {
    const box = figuresContainer();
    const grid = el('div', 'detailed-stats-grid asset-stats');
    grid.append(...figuresFor(item));
    box.replaceChildren();
    if (item.listed === false) box.append(unlistedBadge(item));
    box.append(grid);
    box.hidden = false;
}

/**
 * Replaces the list's figures with /api/live-price's market item (§8.5) when
 * it arrives for the same instrument. A failed request keeps the list's values.
 */
async function refreshLivePrice(item, key) {
    const result = await getLivePrice(item.symbol, item.category);
    if (openKey !== key || !result.ok || !result.data || typeof result.data !== 'object') return;
    if (result.data.category && result.data.category !== item.category) return;
    drawFigures({ ...item, ...result.data });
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
    window.openModal(stock, { market: true, category: item.category });

    const key = `${item.category}:${item.symbol}`;
    openKey = key;
    drawFigures(item);
    renderLensSection(item);
    refreshLivePrice(item, key);

    const watch = document.getElementById('btn-portfolio-action');
    if (watch) watch.hidden = !watchlistSupported(item.category);

    // Any instrument, listed or not, can be recorded in the portfolio (D10)
    const add = document.getElementById('btn-ledger-add');
    if (add) {
        add.hidden = false;
        add.onclick = () => addToPortfolio(item);
    }
}

function addToPortfolio(item) {
    if (typeof window.closeModalWithAnim === 'function') window.closeModalWithAnim();
    if (typeof window.switchTab === 'function') window.switchTab('ledger');
    document.dispatchEvent(new CustomEvent('wolfee_ledger_prefill', {
        detail: { symbol: item.symbol, category: item.category, quantity_unit: item.quantity_unit, currency: item.category === 'crypto' ? 'USDT' : item.currency },
    }));
}
