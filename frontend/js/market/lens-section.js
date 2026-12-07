/**
 * Investor lenses on the instrument sheet (REQ-47 part 4, API_CONTRACT §8.2).
 *
 * Only the lenses that apply to the item's category are offered, and the
 * category is always sent (GRAM is both crypto and gold: without it, 409).
 * A view loads when its lens is chosen. Everything from the API is set as
 * text; nothing is parsed as HTML.
 */

import { getLens } from './market-api.js?v=16.7';
import {
    lensesFor, stanceClass, lensSourceLabel, factValueText, lensErrorText, localTimeText, asOfText,
} from '../core/market-format.js?v=16.7';
import { el, listMessage } from './market-render.js?v=16.7';

const cache = new Map();   // "category:symbol:lens" -> 200 body, for this page view
let current = null;        // { item, request } of the open sheet

function container() {
    let section = document.getElementById('lens-section');
    if (section) return section;
    section = el('section', 'lens-section');
    section.id = 'lens-section';
    section.setAttribute('aria-labelledby', 'lens-title');
    const anchor = document.getElementById('ai-analysis-section') || document.querySelector('#stock-modal .chart-controls');
    if (anchor) anchor.before(section);
    return section;
}

function citedText(item, facts) {
    const refs = Array.isArray(item.fact_refs) ? item.fact_refs : [];
    const cited = refs.map((id) => facts.get(id)).filter(Boolean);
    if (cited.length === 0) return null;
    return `Based on: ${cited.map((fact) => `${fact.label} ${factValueText(fact)}`).join('; ')}`;
}

function itemList(title, items, facts) {
    if (!Array.isArray(items) || items.length === 0) return null;
    const block = el('div', 'lens-block');
    block.append(el('h4', 'lens-block-title', title));
    const list = el('ul', 'lens-items');
    items.forEach((entry) => {
        if (!entry || typeof entry.text !== 'string') return;
        const li = el('li', '', entry.text);
        const cited = citedText(entry, facts);
        if (cited) li.append(el('span', 'lens-cited', cited));
        list.append(li);
    });
    block.append(list);
    return block;
}

function factsTable(facts) {
    if (facts.length === 0) return null;
    const block = el('div', 'lens-block');
    block.append(el('h4', 'lens-block-title', 'Facts used'));
    const list = el('dl', 'lens-facts');
    facts.forEach((fact) => {
        const row = el('div', 'lens-fact');
        const date = asOfText(fact.as_of);
        const value = el('dd', 'lens-fact-value', factValueText(fact));
        if (date) value.append(el('span', 'lens-cited', `as of ${date}`));
        row.append(el('dt', '', fact.label || fact.id), value);
        list.append(row);
    });
    block.append(list);
    return block;
}

function viewFor(body) {
    const facts = Array.isArray(body.facts) ? body.facts.filter((f) => f && typeof f.id === 'string') : [];
    const byId = new Map(facts.map((fact) => [fact.id, fact]));
    const view = el('div', 'lens-view');

    const head = el('div', 'lens-head');
    const method = body.method || {};
    head.append(el('h4', 'lens-method', method.name || body.lens));
    const source = lensSourceLabel(body);
    if (source) {
        const badge = el('span', source === 'Template' ? 'ai-badge is-template' : 'ai-badge', source);
        head.append(badge);
    }
    view.append(head);

    view.append(el('p', `lens-stance ${stanceClass(body.stance)}`, body.stance_label || body.stance || ''));
    if (method.summary) view.append(el('p', 'lens-summary', method.summary));

    [
        itemList('Why', body.reasons, byId),
        itemList('What would change it', body.what_would_change, byId),
        itemList('Risks', body.risks, byId),
        factsTable(facts),
    ].forEach((block) => { if (block) view.append(block); });

    const missing = Array.isArray(body.missing) ? body.missing.filter((m) => typeof m === 'string') : [];
    if (missing.length > 0) {
        const block = el('div', 'lens-block');
        block.append(el('h4', 'lens-block-title', 'Missing inputs'));
        const list = el('ul', 'lens-items');
        missing.forEach((text) => list.append(el('li', '', text)));
        block.append(list);
        view.append(block);
    }

    const times = [];
    const generated = localTimeText(body.generated_at);
    const inputs = asOfText(body.inputs_as_of);   // a date stays a date, no invented time
    if (generated) times.push(`Generated ${generated}`);
    times.push(inputs ? `Inputs as of ${inputs}` : 'Inputs as of: Not available');
    view.append(el('p', 'ai-meta lens-meta', times.join(' · ')));
    if (method.source) view.append(el('p', 'lens-meta', `Method source: ${method.source}`));
    if (body.disclaimer) view.append(el('p', 'ai-disclaimer', body.disclaimer));
    return view;
}

function selectButton(section, lensId) {
    section.querySelectorAll('.lens-tab').forEach((button) => {
        button.setAttribute('aria-pressed', String(button.dataset.lens === lensId));
    });
}

async function showLens(section, item, lensId) {
    const output = section.querySelector('.lens-output');
    selectButton(section, lensId);
    const key = `${item.category}:${item.symbol}:${lensId}`;
    if (cache.has(key)) { output.replaceChildren(viewFor(cache.get(key))); return; }

    const request = {};
    current = { item, request };
    output.setAttribute('aria-busy', 'true');
    output.replaceChildren(listMessage('Loading the view'));
    const result = await getLens(item.symbol, lensId, item.category);
    if (!current || current.request !== request) return;
    output.removeAttribute('aria-busy');

    if (result.ok && result.data && typeof result.data === 'object') {
        cache.set(key, result.data);
        output.replaceChildren(viewFor(result.data));
        return;
    }
    const error = lensErrorText(result);
    output.replaceChildren(listMessage(error.text, { error: !error.hideLens }));
    if (error.hideLens) {
        const button = section.querySelector(`.lens-tab[data-lens="${CSS.escape(lensId)}"]`);
        if (button) button.hidden = true;
    }
}

/** Draws the lens choice for an item; a view loads when a lens is chosen. */
export function renderLensSection(item) {
    const section = container();
    current = null;
    const lenses = lensesFor(item.category);
    section.hidden = lenses.length === 0;
    if (lenses.length === 0) { section.replaceChildren(); return; }

    const title = el('h3', 'lens-title', 'Investor lenses');
    title.id = 'lens-title';
    const intro = el('p', 'lens-intro', 'How a published trading method reads this price history. A description, not a recommendation.');
    const tabs = el('div', 'lens-tabs');
    tabs.setAttribute('role', 'group');
    tabs.setAttribute('aria-label', 'Choose a lens');
    lenses.forEach((lens) => {
        const button = el('button', 'lens-tab secondary-btn', lens.name);
        button.type = 'button';
        button.dataset.lens = lens.id;
        button.setAttribute('aria-pressed', 'false');
        button.addEventListener('click', () => showLens(section, item, lens.id));
        tabs.append(button);
    });
    const output = el('div', 'lens-output');
    output.setAttribute('aria-live', 'polite');
    output.append(el('p', 'lens-hint', 'Choose a lens to see its view.'));
    section.replaceChildren(title, intro, tabs, output);
}

/** A legacy instrument (opportunities, watchlist) has no category: no lenses. */
export function hideLensSection() {
    const section = document.getElementById('lens-section');
    if (section) section.hidden = true;
    current = null;
}
