/**
 * Requests for the market categories and lenses (API_CONTRACT §8.1, §8.2).
 * No session is needed. Every call resolves to
 * { ok, status, data | null, error: string | null, detail, retryAfter }.
 */

import { marketQuery, instrumentPath } from '../core/market-format.js?v=16.8';
import { readableApiError } from '../core/api-errors.js?v=16.8';

function apiBase() {
    return typeof API_URL !== 'undefined' ? API_URL : '';
}

async function getJSON(path, fallback) {
    let res;
    try {
        res = await fetch(`${apiBase()}${path}`, { credentials: 'include' });
    } catch (err) {
        return { ok: false, status: 0, data: null, error: 'Network error. Check your connection and try again.', detail: null, retryAfter: null };
    }
    let body = null;
    try { body = await res.json(); } catch (err) { body = null; }
    if (res.ok) return { ok: true, status: res.status, data: body, error: null, detail: null, retryAfter: null };
    const retry = Number.parseInt(res.headers.get('Retry-After') || '', 10);
    const detail = body && typeof body === 'object' ? body.detail : null;
    const message = typeof detail === 'string' ? detail : readableApiError(body, fallback).message;
    return {
        ok: false, status: res.status, data: null, error: message, detail,
        retryAfter: Number.isFinite(retry) && retry >= 0 ? retry : null,
    };
}

export function getCategories() {
    return getJSON('/api/v1/market/categories', 'The market list could not be loaded.');
}

/** @param {{category?: string, q?: string, sort?: string, limit?: number, offset?: number}} params */
export function getMarket(params) {
    return getJSON(`/api/v1/market?${marketQuery(params)}`, 'Prices could not be loaded.');
}

/** The §8.1 market item for one instrument, refreshed (§8.5); category always sent. */
export function getLivePrice(symbol, category) {
    return getJSON(instrumentPath('/api/live-price', symbol, category), 'The live price could not be loaded.');
}

export function getLens(symbol, lens, category) {
    const query = new URLSearchParams({ lens, category });
    return getJSON(`/api/ai/lens/${encodeURIComponent(symbol)}?${query}`, 'The view could not be loaded.');
}
