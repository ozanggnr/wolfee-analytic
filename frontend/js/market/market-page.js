/**
 * The Market page (REQ-47): a sidebar of the five categories with one search
 * box across all of them, and the selected category's prices.
 *
 * At 1200px and wider the sidebar sits beside the list and can be collapsed;
 * the open/closed state is remembered. Below 1200px it is a drawer: a menu
 * button opens it over a dimmed backdrop; a tap on the backdrop, Escape or a
 * choice closes it. The bottom tab bar is unchanged.
 */

import { getCategories, getMarket } from './market-api.js?v=16.4';
import {
    CATEGORIES, DEFAULT_CATEGORY, PAGE_SIZE, SIDEBAR_STORAGE_KEY, isCategory, categoryName,
    countLabel, updatedText, sidebarOpenFromStorage, localTimeText,
} from '../core/market-format.js?v=16.4';
import { categoryEntry, searchResult, listMessage, skeletonRows, marketRow, el } from './market-render.js?v=16.4';
import { openAsset } from './asset-sheet.js?v=16.4';

const DRAWER_QUERY = window.matchMedia('(max-width: 1199px)');
const CATEGORY_STORAGE_KEY = 'wolfee_market_category';
const SEARCH_DEBOUNCE_MS = 250;
const SEARCH_LIMIT = 20;
const POLL_MS = 60000;

const state = {
    category: DEFAULT_CATEGORY,
    categories: [],
    desktopOpen: true,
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

function isDrawer() {
    return DRAWER_QUERY.matches;
}

function applySidebar() {
    const layout = $('market-view');
    const sidebar = $('market-sidebar');
    const backdrop = $('sidebar-backdrop');
    if (!layout || !sidebar || !backdrop) return;

    const drawer = isDrawer();
    const open = drawer ? state.drawerOpen : state.desktopOpen;
    layout.classList.toggle('sidebar-collapsed', !drawer && !open);
    sidebar.classList.toggle('is-open', drawer && open);
    sidebar.inert = !open;
    backdrop.hidden = !(drawer && open);
    document.body.classList.toggle('drawer-open', drawer && open);

    document.querySelectorAll('[data-sidebar-toggle]').forEach((button) => {
        button.setAttribute('aria-expanded', String(open));
        const label = drawer ? 'Markets' : (open ? 'Hide markets' : 'Show markets');
        button.setAttribute('aria-label', label);
        const text = button.querySelector('.toggle-text');
        if (text) text.textContent = drawer ? 'Markets' : (open ? 'Hide markets' : 'Markets');
    });
    const close = $('sidebar-close');
    if (close) close.setAttribute('aria-label', drawer ? 'Close markets' : 'Hide markets');
}

function openDrawer() {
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
    if (isDrawer()) {
        if (state.drawerOpen) closeDrawer();
        else openDrawer();
        return;
    }
    state.desktopOpen = !state.desktopOpen;
    writeStorage(SIDEBAR_STORAGE_KEY, state.desktopOpen ? '1' : '0');
    applySidebar();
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
    writeStorage(CATEGORY_STORAGE_KEY, category);
    renderCategories();
    loadView();
    if (isDrawer()) closeDrawer({ restoreFocus: false });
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
    if (!quiet) {
        rows.replaceChildren(skeletonRows(8));
        rows.setAttribute('aria-busy', 'true');
        status.replaceChildren();
    }

    const result = await getMarket({ category: state.category, limit: PAGE_SIZE, offset: 0 });
    if (request !== state.viewRequest) return;
    rows.removeAttribute('aria-busy');

    if (!result.ok) {
        if (!quiet) rows.replaceChildren();
        status.replaceChildren(listMessage(result.error, { error: true }));
        return;
    }
    const items = Array.isArray(result.data.items) ? result.data.items : [];
    remember(items);
    status.replaceChildren();
    if (items.length === 0) {
        rows.replaceChildren();
        status.replaceChildren(listMessage('No prices yet'));
        return;
    }
    rows.replaceChildren(...items.map((item) => marketRow(item)));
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
    if (isDrawer()) closeDrawer({ restoreFocus: false });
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
        if (event.key === 'Escape' && isDrawer() && state.drawerOpen) {
            event.preventDefault();
            closeDrawer();
        }
    });
    DRAWER_QUERY.addEventListener('change', () => {
        state.drawerOpen = false;
        document.body.classList.remove('drawer-open');
        applySidebar();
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
    state.desktopOpen = sidebarOpenFromStorage(readStorage(SIDEBAR_STORAGE_KEY));
    const saved = readStorage(CATEGORY_STORAGE_KEY);
    if (isCategory(saved)) state.category = saved;
    state.categories = CATEGORIES.map((category) => ({ category, label: categoryName(category), loading: true }));

    bind();
    applySidebar();
    renderCategories();
    loadCategories();
    loadView();
    startPolling();
}

if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
else start();
