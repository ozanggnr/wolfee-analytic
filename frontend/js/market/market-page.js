/**
 * The Market page (REQ-47): a sidebar of the five categories with one search
 * box across all of them, and the selected category's prices.
 *
 * At 1200px and wider the sidebar sits beside the list and can be collapsed;
 * the open/closed state is remembered. Below 1200px it is a drawer: a menu
 * button opens it over a dimmed backdrop; a tap on the backdrop, Escape or a
 * choice closes it. The bottom tab bar is unchanged.
 */

import { getCategories, getMarket } from './market-api.js?v=16.8';
import {
    CATEGORIES, DEFAULT_CATEGORY, PAGE_SIZE, isCategory, categoryName,
    countLabel, updatedText, localTimeText,
    SORT_OPTIONS, DEFAULT_SORT, isSort, rangeText, QUERY_MAX_LENGTH, usesCards,
} from '../core/market-format.js?v=16.8';
import { categoryEntry, searchResult, listMessage, skeletonRows, marketRow, marketCard, skeletonCards, el } from './market-render.js?v=16.8';
import { openAsset } from './asset-sheet.js?v=16.8';

const CATEGORY_STORAGE_KEY = 'wolfee_market_category';
const SEARCH_DEBOUNCE_MS = 250;
const SEARCH_LIMIT = 20;
const POLL_MS = 60000;

const state = {
    category: DEFAULT_CATEGORY,
    sort: DEFAULT_SORT,
    q: '',
    offset: 0,
    total: 0,
    viewTimer: null,
    categories: [],
    drawerOpen: false,
    returnFocus: null,
    viewRequest: 0,
    searchRequest: 0,
    searchTimer: null,
    pollTimer: null,
    items: new Map(),   // "category:symbol" -> MarketItem, for the rows and results on screen
};

const $ = (id) => document.getElementById(id);

function readStorage(key) {
    try { return window.localStorage.getItem(key); } catch (err) { return null; }
}

function writeStorage(key, value) {
    try { window.localStorage.setItem(key, value); } catch (err) { /* private mode: not remembered */ }
}

// ---------- Sidebar and drawer ----------

// The markets panel opens over the page from the top-bar menu button, at every
// width. It closes on a selection, on a backdrop tap and on Escape.
function applySidebar() {
    const sidebar = $('market-sidebar');
    const backdrop = $('sidebar-backdrop');
    if (!sidebar || !backdrop) return;
    const open = state.drawerOpen;
    sidebar.classList.toggle('is-open', open);
    sidebar.inert = !open;
    backdrop.hidden = !open;
    document.body.classList.toggle('drawer-open', open);
    document.documentElement.classList.toggle('drawer-open', open);   // no page scroll behind the panel
    document.querySelectorAll('[data-sidebar-toggle]').forEach((button) => {
        button.setAttribute('aria-expanded', String(open));
        button.setAttribute('aria-label', open ? 'Close markets' : 'Open markets');
    });
}

/** The panel starts under the top bar, whatever its height (safe area included). */
function measurePanelTop() {
    const header = $('navbar-wrapper');
    if (!header) return;
    const bottom = Math.max(0, Math.round(header.getBoundingClientRect().bottom));
    document.documentElement.style.setProperty('--panel-top', `${bottom}px`);
}

window.addEventListener('resize', () => { if (state.drawerOpen) measurePanelTop(); });

function openDrawer() {
    measurePanelTop();
    state.returnFocus = document.activeElement;
    state.drawerOpen = true;
    applySidebar();
    const search = $('market-search');
    if (search) search.focus();
}

function closeDrawer({ restoreFocus = true } = {}) {
    if (!state.drawerOpen) return;
    state.drawerOpen = false;
    applySidebar();
    if (restoreFocus && state.returnFocus && typeof state.returnFocus.focus === 'function') state.returnFocus.focus();
    state.returnFocus = null;
}

function toggleSidebar() {
    if (state.drawerOpen) closeDrawer();
    else openDrawer();
}

/** The category list lives in the market tab: a choice made elsewhere goes there. */
function showMarketTab() {
    const view = $('market-view');
    if (view && view.classList.contains('hidden') && typeof window.switchTab === 'function') window.switchTab('market');
}

// ---------- Categories ----------

function renderCategories() {
    const list = $('category-list');
    if (!list) return;
    list.replaceChildren(...state.categories.map((entry) => categoryEntry(entry, entry.category === state.category)));
}

async function loadCategories() {
    const result = await getCategories();
    const status = $('category-list-status');
    if (!result.ok) {
        if (status) status.replaceChildren(listMessage(result.error, { error: true }));
        return false;
    }
    if (status) status.replaceChildren();
    const items = Array.isArray(result.data && result.data.items) ? result.data.items : [];
    state.categories = items.filter((entry) => entry && isCategory(entry.category));
    renderCategories();
    renderViewHeader();
    renderLiveLabel();
    return true;
}

function selectCategory(category) {
    if (!isCategory(category)) return;
    state.category = category;
    state.offset = 0;
    state.q = '';
    const filter = $('category-search');
    if (filter) filter.value = '';
    writeStorage(CATEGORY_STORAGE_KEY, category);
    renderCategories();
    loadView();
    closeDrawer({ restoreFocus: false });
    showMarketTab();
    const heading = $('category-title');
    if (heading) heading.focus({ preventScroll: false });
}

function renderLiveLabel() {
    const label = $('live-label');
    const dot = $('live-dot');
    const times = state.categories.map((entry) => entry.as_of).filter(Boolean).sort();
    const newest = times.length > 0 ? localTimeText(times[times.length - 1]) : null;
    if (label) label.textContent = newest ? `Updated ${newest}` : 'No prices yet';
    if (dot) dot.dataset.state = 'live';
}

// ---------- Category view ----------

function currentEntry() {
    return state.categories.find((entry) => entry.category === state.category) || null;
}

function renderViewHeader() {
    const title = $('category-title');
    const meta = $('category-meta');
    if (title) title.textContent = categoryName(state.category);
    const entry = currentEntry();
    if (meta) meta.textContent = entry ? `${countLabel(entry.count)} · ${updatedText(entry.as_of)}` : '';
}

function remember(items) {
    items.forEach((item) => state.items.set(`${item.category}:${item.symbol}`, item));
}

async function loadView({ quiet = false } = {}) {
    const rows = $('category-rows');
    const status = $('category-status');
    if (!rows || !status) return;
    const request = ++state.viewRequest;
    renderViewHeader();
    const cards = usesCards(state.category);
    rows.classList.toggle('market-rows', !cards);
    rows.classList.toggle('stock-grid-style', cards);
    rows.classList.toggle('market-cards', cards);
    if (!quiet) {
        rows.replaceChildren(cards ? skeletonCards(6) : skeletonRows(8));
        rows.setAttribute('aria-busy', 'true');
        status.replaceChildren();
    }

    const result = await getMarket({ category: state.category, q: state.q, sort: state.sort, limit: PAGE_SIZE, offset: state.offset });
    if (request !== state.viewRequest) return;
    rows.removeAttribute('aria-busy');

    if (!result.ok) {
        if (!quiet) { rows.replaceChildren(); renderPager(0); }
        status.replaceChildren(listMessage(result.error, { error: true }));
        return;
    }
    const items = Array.isArray(result.data.items) ? result.data.items : [];
    state.total = Number.isInteger(result.data.total) ? result.data.total : items.length;
    if (items.length === 0 && state.offset > 0 && state.total > 0) {
        // The list shrank under the current page: go back to its last page
        state.offset = Math.max(0, Math.floor((state.total - 1) / PAGE_SIZE) * PAGE_SIZE);
        loadView({ quiet });
        return;
    }
    remember(items);
    status.replaceChildren();
    renderPager(items.length);
    if (items.length === 0) {
        rows.replaceChildren();
        status.replaceChildren(listMessage(state.q
            ? `No instruments in ${categoryName(state.category)} match "${state.q}".`
            : 'No prices yet'));
        return;
    }
    rows.replaceChildren(...items.map((item) => (cards ? marketCard(item) : marketRow(item))));
}

// ---------- Paging, sorting and search within the category ----------

function renderPager(shown) {
    const pager = $('category-pager');
    if (!pager) return;
    if (shown === 0) { pager.replaceChildren(); return; }
    const range = el('p', 'pager-range', rangeText(state.offset, shown, state.total));
    range.setAttribute('aria-live', 'polite');
    const prev = el('button', 'secondary-btn', 'Previous');
    prev.type = 'button';
    prev.dataset.page = 'prev';
    prev.disabled = state.offset === 0;
    const next = el('button', 'secondary-btn', 'Next');
    next.type = 'button';
    next.dataset.page = 'next';
    next.disabled = state.offset + shown >= state.total;
    const buttons = el('div', 'pager-buttons');
    buttons.append(prev, next);
    pager.replaceChildren(range, buttons);
}

function goToPage(direction) {
    const next = state.offset + (direction === 'next' ? PAGE_SIZE : -PAGE_SIZE);
    if (next < 0 || next >= state.total) return;
    state.offset = next;
    loadView();
    const heading = $('category-title');
    if (heading) heading.scrollIntoView({ block: 'start', behavior: 'smooth' });
}

function buildControls() {
    const controls = $('category-controls');
    if (!controls) return;

    const searchField = el('div', 'field');
    const searchLabel = el('label', '', 'Search this category');
    searchLabel.htmlFor = 'category-search';
    const search = el('input');
    search.type = 'search';
    search.id = 'category-search';
    search.maxLength = QUERY_MAX_LENGTH;
    search.autocomplete = 'off';
    search.spellcheck = false;
    search.placeholder = 'Symbol or name';
    search.addEventListener('input', () => {
        clearTimeout(state.viewTimer);
        state.viewTimer = setTimeout(() => {
            state.q = search.value.trim();
            state.offset = 0;
            loadView();
        }, SEARCH_DEBOUNCE_MS);
    });
    searchField.append(searchLabel, search);

    const sortField = el('div', 'field');
    const sortLabel = el('label', '', 'Sort by');
    sortLabel.htmlFor = 'category-sort';
    const sort = el('select');
    sort.id = 'category-sort';
    SORT_OPTIONS.forEach((option) => {
        const node = el('option', '', option.label);
        node.value = option.value;
        sort.append(node);
    });
    sort.value = state.sort;
    sort.addEventListener('change', () => {
        if (!isSort(sort.value)) return;
        state.sort = sort.value;
        state.offset = 0;
        loadView();
    });
    sortField.append(sortLabel, sort);

    controls.replaceChildren(searchField, sortField);
}

// ---------- Search across all categories ----------

function clearSearch() {
    const results = $('market-search-results');
    if (results) {
        results.replaceChildren();
        results.hidden = true;
    }
}

async function runSearch(text) {
    const results = $('market-search-results');
    if (!results) return;
    const request = ++state.searchRequest;
    results.hidden = false;
    results.replaceChildren(listMessage('Searching'));

    const result = await getMarket({ q: text, limit: SEARCH_LIMIT, offset: 0 });
    if (request !== state.searchRequest) return;
    if (!result.ok) {
        results.replaceChildren(listMessage(result.error, { error: true }));
        return;
    }
    const items = Array.isArray(result.data.items) ? result.data.items : [];
    remember(items);
    if (items.length === 0) {
        results.replaceChildren(listMessage('No instruments match.'));
        return;
    }
    const total = Number.isInteger(result.data.total) ? result.data.total : items.length;
    const list = el('ul', 'market-result-list');
    list.append(...items.map(searchResult));
    const summary = listMessage(total > items.length
        ? `Showing ${items.length} of ${total} matches. Type more to narrow the search.`
        : `${total} ${total === 1 ? 'match' : 'matches'}`);
    results.replaceChildren(summary, list);
}

function onSearchInput(event) {
    const text = event.target.value.trim();
    clearTimeout(state.searchTimer);
    if (text === '') {
        state.searchRequest += 1;
        clearSearch();
        return;
    }
    state.searchTimer = setTimeout(() => runSearch(text), SEARCH_DEBOUNCE_MS);
}

// ---------- Opening an instrument ----------

function openFromButton(button) {
    const item = state.items.get(`${button.dataset.category}:${button.dataset.symbol}`);
    if (!item) return;
    closeDrawer({ restoreFocus: false });
    openAsset(item);
}

// ---------- Polling ----------

function marketVisible() {
    const view = $('market-view');
    return Boolean(view) && !view.classList.contains('hidden') && !document.hidden;
}

function startPolling() {
    clearInterval(state.pollTimer);
    state.pollTimer = setInterval(async () => {
        if (!marketVisible()) return;
        const dot = $('live-dot');
        if (dot) dot.dataset.state = 'fetching';
        const ok = await loadCategories();
        if (!ok && dot) dot.dataset.state = 'error';
        loadView({ quiet: true });
    }, POLL_MS);
}

// ---------- Start ----------

function bind() {
    document.querySelectorAll('[data-sidebar-toggle]').forEach((button) => button.addEventListener('click', toggleSidebar));
    const close = $('sidebar-close');
    if (close) close.addEventListener('click', toggleSidebar);
    const backdrop = $('sidebar-backdrop');
    if (backdrop) backdrop.addEventListener('click', () => closeDrawer());

    document.addEventListener('keydown', (event) => {
        if (event.key === 'Escape' && state.drawerOpen) {
            event.preventDefault();
            closeDrawer();
        }
    });

    const pager = $('category-pager');
    if (pager) pager.addEventListener('click', (event) => {
        const button = event.target.closest('button[data-page]');
        if (button && !button.disabled) goToPage(button.dataset.page);
    });

    const list = $('category-list');
    if (list) list.addEventListener('click', (event) => {
        const button = event.target.closest('.category-item');
        if (button) selectCategory(button.dataset.category);
    });

    const search = $('market-search');
    if (search) {
        search.addEventListener('input', onSearchInput);
        search.addEventListener('keydown', (event) => {
            if (event.key === 'Escape' && search.value !== '') {
                event.stopPropagation();
                search.value = '';
                clearSearch();
            }
        });
    }

    ['market-search-results', 'category-rows'].forEach((id) => {
        const node = $(id);
        if (node) node.addEventListener('click', (event) => {
            const button = event.target.closest('button[data-symbol]');
            if (button) openFromButton(button);
        });
    });

    document.addEventListener('visibilitychange', () => {
        if (!document.hidden && marketVisible()) { loadCategories(); loadView({ quiet: true }); }
    });
}

function start() {
    if (!$('market-view')) return;
    const saved = readStorage(CATEGORY_STORAGE_KEY);
    if (isCategory(saved)) state.category = saved;
    state.categories = CATEGORIES.map((category) => ({ category, label: categoryName(category), loading: true }));

    buildControls();
    bind();
    applySidebar();
    renderCategories();
    loadCategories();
    loadView();
    startPolling();
}

if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
else start();
