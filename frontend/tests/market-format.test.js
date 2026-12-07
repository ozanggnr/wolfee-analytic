import { test } from 'node:test';
import assert from 'node:assert/strict';

import {
    CATEGORIES, categoryName, unlistedText, decimalText, priceText, countText, changeText,
    freshnessLabel, localTimeText, freshnessLine, marketQuery, sidebarOpenFromStorage,
    countLabel, updatedText, NOT_AVAILABLE,
} from '../js/core/market-format.js';

test('the five categories in the sidebar order', () => {
    assert.deepEqual(CATEGORIES, ['gold_tr', 'commodity', 'bist100', 'sp500', 'crypto']);
    assert.equal(categoryName('gold_tr'), 'Turkish Gold');
    assert.equal(categoryName('nope'), null);
});

test('an unlisted result names the list it is not in', () => {
    assert.equal(unlistedText('sp500'), 'Not in the S&P 500 list');
    assert.equal(unlistedText('bist100'), 'Not in the BIST 100 list');
    assert.equal(unlistedText(undefined), 'Not in a current list');
});

test('decimal strings are grouped and never rounded', () => {
    assert.equal(decimalText('42360.100000'), '42,360.10');
    assert.equal(decimalText('85.82000000'), '85.82');
    assert.equal(decimalText('0.000012345678'), '0.000012345678');
    assert.equal(decimalText('15.1'), '15.10');
    assert.equal(decimalText('184.369995'), '184.369995');
    assert.equal(decimalText('1200'), '1,200');
    assert.equal(decimalText('-3.5'), '-3.50');
    assert.equal(decimalText(null), null);
    assert.equal(decimalText(12.5), null);
    assert.equal(decimalText('1e5'), null);
});

test('a price shows its currency, a missing one shows Not available', () => {
    assert.equal(priceText('92.330002', 'USD'), '92.330002 USD');
    assert.equal(priceText(null, 'USD'), NOT_AVAILABLE);
});

test('a count such as volume is a whole grouped number', () => {
    assert.equal(countText('9471518.0'), '9,471,518');
    assert.equal(countText(null), NOT_AVAILABLE);
});

test('a change is signed and rounded to 2 decimals', () => {
    assert.deepEqual(changeText('7.828'), { text: '+7.83%', direction: 'up' });
    assert.deepEqual(changeText('-0.28'), { text: '-0.28%', direction: 'down' });
    assert.deepEqual(changeText('0.001'), { text: '0.00%', direction: 'flat' });
    assert.deepEqual(changeText(null), { text: NOT_AVAILABLE, direction: null });
});

test('freshness labels follow API_CONTRACT §8.4', () => {
    assert.equal(freshnessLabel('realtime'), 'Real-time');
    assert.equal(freshnessLabel('delayed'), 'Delayed');
    assert.equal(freshnessLabel('end_of_day'), 'End of day');
    assert.equal(freshnessLabel('stale'), 'Stale');
    assert.equal(freshnessLabel('live'), null);
});

test('times are local; a time without a zone is read as UTC', () => {
    const withZone = localTimeText('2026-12-07T09:54:08.396095+00:00');
    const withoutZone = localTimeText('2026-12-07T09:54:08.396095');
    assert.ok(withZone && withZone.includes('Dec'));
    assert.equal(withZone, withoutZone);
    assert.equal(localTimeText('not a time'), null);
    assert.equal(localTimeText(null), null);
});

test('a freshness line joins the label and the time, leaving out missing parts', () => {
    assert.match(freshnessLine('2026-12-07T09:54:08Z', 'delayed'), /^Delayed · \d+ Dec, \d{2}:\d{2}$/);
    assert.equal(freshnessLine(null, 'stale'), 'Stale');
    assert.equal(freshnessLine(null, null), NOT_AVAILABLE);
});

test('the market query leaves out a blank q and cuts a long one to 40 characters', () => {
    assert.equal(marketQuery({ category: 'bist100', sort: 'symbol' }), 'category=bist100&sort=symbol&limit=50&offset=0');
    assert.equal(marketQuery({ q: '  gram ', limit: 20 }), 'q=gram&limit=20&offset=0');
    assert.equal(marketQuery({ category: 'bogus', q: 'x'.repeat(60) }), `q=${'x'.repeat(40)}&limit=50&offset=0`);
    assert.equal(marketQuery({ category: 'crypto', offset: -5 }), 'category=crypto&limit=50&offset=0');
});

test('the sidebar is open unless closed was remembered', () => {
    assert.equal(sidebarOpenFromStorage(null), true);
    assert.equal(sidebarOpenFromStorage('1'), true);
    assert.equal(sidebarOpenFromStorage('0'), false);
});

test('category counts and update times', () => {
    assert.equal(countLabel(101), '101 instruments');
    assert.equal(countLabel(1), '1 instrument');
    assert.equal(countLabel(503), '503 instruments');
    assert.equal(countLabel(null), NOT_AVAILABLE);
    assert.equal(updatedText(null), 'No prices yet');
    assert.match(updatedText('2026-12-07T09:54:08Z'), /^Updated \d+ Dec, \d{2}:\d{2}$/);
});

import {
    SORT_OPTIONS, isSort, rangeText, unitPhrase, cryptoBasisText, cryptoQuote,
    watchlistSupported,
} from '../js/core/market-format.js';

test('the four sort orders of the API', () => {
    assert.deepEqual(SORT_OPTIONS.map((o) => o.value), ['symbol', 'name', 'change_pct_desc', 'change_pct_asc']);
    assert.equal(isSort('change_pct_asc'), true);
    assert.equal(isSort('price'), false);
});

test('a page range shows the total', () => {
    assert.equal(rangeText(0, 50, 101), '1 to 50 of 101');
    assert.equal(rangeText(100, 1, 101), '101 to 101 of 101');
    assert.equal(rangeText(0, 25, 25), '1 to 25 of 25');
    assert.equal(rangeText(0, 0, 0), 'No results');
});

test('gold units and crypto TRY basis read as text', () => {
    assert.equal(unitPhrase('gram'), 'per gram');
    assert.equal(unitPhrase('piece'), 'per piece');
    assert.equal(unitPhrase('nope'), null);
    assert.equal(cryptoBasisText('try_pair'), 'From the TRY trading pair');
    assert.equal(cryptoBasisText('usdt_try_rate'), 'Converted at the USDT/TRY rate');
    assert.equal(cryptoBasisText(null), null);
});

test('a crypto fallback price stays USD, never relabelled USDT', () => {
    assert.deepEqual(cryptoQuote({ price: '85.8', currency: 'USDT', crypto: { price_usdt: '85.82' } }), { value: '85.82', currency: 'USDT' });
    assert.deepEqual(cryptoQuote({ price: '85.8', currency: 'USD', crypto: { price_usdt: null } }), { value: '85.8', currency: 'USD' });
    assert.deepEqual(cryptoQuote({ price: null, currency: 'USDT', crypto: null }), { value: null, currency: 'USDT' });
});

test('the watchlist is offered only where the API can hold the item', () => {
    assert.equal(watchlistSupported('sp500'), true);
    assert.equal(watchlistSupported('crypto'), false);
    assert.equal(watchlistSupported('gold_tr'), false);
});

import { lensesFor, stanceClass, lensSourceLabel, factValueText, lensErrorText } from '../js/core/market-format.js';

test('only the lenses that apply to a category are offered (§8.3)', () => {
    const ids = (c) => lensesFor(c).map((l) => l.id);
    assert.deepEqual(ids('bist100'), ['darvas-box', 'turtle-trading', 'seykota-systematic-trend', 'minervini-vcp']);
    assert.deepEqual(ids('sp500'), ['darvas-box', 'turtle-trading', 'seykota-systematic-trend', 'minervini-vcp']);
    assert.deepEqual(ids('crypto'), ['turtle-trading', 'seykota-systematic-trend']);
    assert.deepEqual(ids('commodity'), ['turtle-trading', 'seykota-systematic-trend']);
    assert.deepEqual(ids('gold_tr'), ['turtle-trading', 'seykota-systematic-trend']);
    assert.deepEqual(ids('bogus'), []);
});

test('the source badge reads AI generated or Template', () => {
    assert.equal(lensSourceLabel({ generated_by: 'gemini-2.5-flash', is_fallback: false }), 'AI generated');
    assert.equal(lensSourceLabel({ generated_by: 'template', is_fallback: false }), 'Template');
    assert.equal(lensSourceLabel({ generated_by: 'gemini-2.5-flash', is_fallback: true }), 'Template');
    assert.equal(lensSourceLabel(null), null);
    assert.equal(stanceClass('aligned'), 'is-aligned');
    assert.equal(stanceClass('whatever'), 'is-insufficient');
});

test('fact values carry their unit', () => {
    assert.equal(factValueText({ value: '312.50', unit: 'TRY' }), '312.50 TRY');
    assert.equal(factValueText({ value: '12.5', unit: '%' }), '12.50%');
    assert.equal(factValueText({ value: '252', unit: 'sessions' }), '252 sessions');
    assert.equal(factValueText({ value: 'rising', unit: null }), 'rising');
    assert.equal(factValueText({ value: null, unit: 'TRY' }), NOT_AVAILABLE);
});

test('lens errors: 422 hides the lens, 429 uses the retry time', () => {
    assert.deepEqual(lensErrorText({ status: 422, detail: { code: 'lens_not_applicable' } }), { text: 'This view does not apply to this instrument.', hideLens: true });
    assert.equal(lensErrorText({ status: 429, retryAfter: 30 }).text, 'Too many requests. Try again in 30 s.');
    assert.equal(lensErrorText({ status: 429, retryAfter: null }).text, 'Too many requests. Try again shortly.');
    assert.equal(lensErrorText({ status: 404, detail: 'Unknown symbol.' }).text, 'Unknown symbol.');
    assert.equal(lensErrorText({ status: 500, detail: '<b>x</b>' }).text, 'The lens view is unavailable.');
});

import { asOfText } from '../js/core/market-format.js';

test('a fact dated by day shows the day, without an invented time', () => {
    assert.equal(asOfText('2026-12-04'), '4 Dec 2026');
    assert.match(asOfText('2026-12-04T10:00:00Z'), /^4 Dec, \d{2}:\d{2}$/);
    assert.equal(asOfText(null), null);
});

import { priceTimeText, DATA_NOTICE } from '../js/core/market-format.js';

test('older endpoints show the time they send and nothing invented', () => {
    assert.match(priceTimeText({ updated_at: '2026-12-07T10:10:12Z' }), /^\d+ Dec, \d{2}:\d{2}$/);
    assert.match(priceTimeText({ as_of: '2026-12-07T10:10:12Z', freshness: 'end_of_day' }), /^End of day · \d+ Dec, \d{2}:\d{2}$/);
    assert.equal(priceTimeText({ price: 313 }), 'Price time not available');
    assert.equal(priceTimeText(null), 'Price time not available');
});

test('the data notice is the exact agreed text', () => {
    assert.equal(DATA_NOTICE, 'Prices come from third-party public sources and may be delayed. Not investment advice.');
});

import {
    instrumentPath, chartPeriodsFor, analysisAvailable, chartErrorText, analysisErrorText,
} from '../js/core/market-format.js';

test('legacy routes always carry the category and an encoded symbol (§8.5)', () => {
    assert.equal(instrumentPath('/api/live-price', 'GRAM', 'gold_tr'), '/api/live-price/GRAM?category=gold_tr');
    assert.equal(instrumentPath('/api/chart', 'GC=F', 'commodity', '1y'), '/api/chart/GC%3DF/1y?category=commodity');
    assert.equal(instrumentPath('/api/ai/analyze', 'BRK.B', 'sp500'), '/api/ai/analyze/BRK.B?category=sp500');
    assert.equal(instrumentPath('/api/chart', 'A/B', 'bogus', '1y'), '/api/chart/A%2FB/1y');
    assert.equal(instrumentPath('/api/chart', '', 'crypto'), null);
});

test('crypto and gold offer daily chart periods only', () => {
    const values = (c) => chartPeriodsFor(c).map((p) => p.value);
    assert.deepEqual(values('crypto'), ['1mo', '1y', '5y']);
    assert.deepEqual(values('gold_tr'), ['1mo', '1y', '5y']);
    assert.deepEqual(values('sp500'), ['1d', '1mo', '1y', '5y']);
    assert.deepEqual(values('commodity'), ['1d', '1mo', '1y', '5y']);
});

test('the analysis panel is for BIST 100, S&P 500 and commodities', () => {
    assert.equal(analysisAvailable('bist100'), true);
    assert.equal(analysisAvailable('sp500'), true);
    assert.equal(analysisAvailable('commodity'), true);
    assert.equal(analysisAvailable('crypto'), false);
    assert.equal(analysisAvailable('gold_tr'), false);
});

test('chart errors read as clear empty states', () => {
    assert.equal(chartErrorText(422, { detail: { code: 'intraday_not_available' } }), 'Only daily periods are available for this instrument.');
    assert.equal(chartErrorText(404, { detail: 'No data' }), 'No price history is stored for this period.');
    assert.match(chartErrorText(409, { detail: { code: 'ambiguous_symbol' } }), /more than one market/);
    assert.equal(chartErrorText(500, '<b>x</b>'), 'Chart data is not available for this period.');
});

test('analysis 422 hides the panel; other errors keep it with a message', () => {
    assert.equal(analysisErrorText(422, { detail: { code: 'analysis_not_available' } }).hide, true);
    assert.equal(analysisErrorText(409, { code: 'ambiguous_symbol' }).hide, false);
    assert.equal(analysisErrorText(500, null).hide, false);
});

test('REQ-53: no watchlist for crypto and gold', () => {
    assert.equal(watchlistSupported('crypto'), false);
    assert.equal(watchlistSupported('gold_tr'), false);
    assert.equal(watchlistSupported('bist100'), true);
});

test('exchange rates, watchlist and opportunities show the as_of and label the API now sends (§8.5)', () => {
    const rate = { pair: 'USD/TRY', updated_at: '2026-12-07T10:05:10Z', as_of: '2026-12-07T13:43:52Z', freshness: 'delayed' };
    assert.match(priceTimeText(rate), /^Delayed · 7 Dec, \d{2}:\d{2}$/);
    assert.equal(priceTimeText({ ticker: 'THYAO', as_of: null, freshness: 'stale' }), 'Stale');
    assert.match(priceTimeText({ symbol: 'BTC', as_of: '2026-12-07T13:43:52Z', freshness: 'realtime' }), /^Real-time · /);
});

import { usesCards, compactCountText, trendText } from '../js/core/market-format.js';

test('shares use the card grid; gold, commodities and crypto stay rows', () => {
    assert.equal(usesCards('bist100'), true);
    assert.equal(usesCards('sp500'), true);
    assert.equal(usesCards('gold_tr'), false);
    assert.equal(usesCards('commodity'), false);
    assert.equal(usesCards('crypto'), false);
});

test('card volume is compact and never invented', () => {
    assert.equal(compactCountText('20623608.0'), '20.62M');
    assert.equal(compactCountText('1500'), '1.5K');
    assert.equal(compactCountText('2100000000'), '2.10B');
    assert.equal(compactCountText('950'), '950');
    assert.equal(compactCountText(null), NOT_AVAILABLE);
    assert.equal(compactCountText('n/a'), NOT_AVAILABLE);
});

test('card trend follows the day change', () => {
    assert.deepEqual(trendText('-1.31'), { text: 'Down today', direction: 'down' });
    assert.deepEqual(trendText('0.40'), { text: 'Up today', direction: 'up' });
    assert.deepEqual(trendText(null), { text: NOT_AVAILABLE, direction: null });
});
