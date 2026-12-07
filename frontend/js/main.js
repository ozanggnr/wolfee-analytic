// Main App Logic: exchange rates, the market insight and opportunities.
// The market lists, sidebar and search are in js/market/market-page.js (REQ-47).
let currentSymbol = null;   // the instrument open in the sheet (ui.js, chart.js)
let _pollInterval = null;
const POLL_INTERVAL_MS = 60000; // 60 seconds

// Pause auto-polling when browser tab is inactive to reduce bandwidth and server load
document.addEventListener('visibilitychange', () => {
    if (document.hidden) {
        if (_pollInterval) {
            clearInterval(_pollInterval);
            _pollInterval = null;
        }
    } else {
        pollForUpdates();
        startAutoPoll();
    }
});

async function init() {
    await loadExchangeRates();
    loadAIInsight();
    loadOpportunities();
    startAutoPoll();
}

function startAutoPoll() {
    if (_pollInterval) clearInterval(_pollInterval);
    _pollInterval = setInterval(pollForUpdates, POLL_INTERVAL_MS);
}

async function pollForUpdates() {
    await Promise.all([loadExchangeRates(), loadOpportunities()]);
}

async function loadExchangeRates() {
    try {
        const res = await fetch(`${API_URL}/api/exchange-rates`);
        if (!res.ok) return;
        const data = await res.json();
        renderExchangeRates(data.rates || []);
    } catch (e) { console.warn('Exchange rates unavailable:', e); }
}

async function loadAIInsight() {
    const aiSection = document.getElementById('ai-section');
    if (aiSection) aiSection.classList.remove('hidden');
    try {
        const res = await fetch(`${API_URL}/api/insight`);
        if (!res.ok) throw new Error('Insight unavailable');
        const data = await res.json();
        const aiTextEl = document.getElementById('ai-text');
        if (aiTextEl) {
            renderAIResponse(aiTextEl, data, 'insight', [], document.getElementById('ai-source-badge'));
            addAIShowMore(aiTextEl);
        }
    } catch (e) {
        const badge = document.getElementById('ai-source-badge');
        if (badge) badge.hidden = true;
        const aiTextEl = document.getElementById('ai-text');
        if (aiTextEl) {
            aiTextEl.innerHTML = '<p class="inline-error" role="alert">Market insight is not available right now. It will load on the next visit.</p>';
        }
    }
}

async function loadOpportunities() {
    try {
        const res = await fetch(`${API_URL}/api/opportunities`);
        const data = await res.json();
        renderOpportunities(data.opportunities || []);
    } catch (e) { console.error('Opportunities error:', e); }
}

// Refresh
window.refreshMarket = async function() {
    const loader = document.getElementById('loader');
    loader.classList.remove('hidden');
    try {
        // Trigger backend refresh
        await fetch(`${API_URL}/api/refresh`, { method: 'POST' });
        // Wait a moment then reload data
        await new Promise(r => setTimeout(r, 2000));
        await init();
    } catch(e) {
        console.error('Refresh error:', e);
    } finally {
        loader.classList.add('hidden');
    }
}

// Portfolio Excel Export
function setExportStatus(text, isError = false) {
    const status = document.getElementById('export-status');
    if (!status) return;
    status.textContent = text;
    status.className = isError ? 'export-status inline-error' : 'export-status';
    status.hidden = text === '';
}

window.triggerExport = async function(period) {
    const card = document.querySelector(`.export-card[onclick="triggerExport('${period}')"]`);
    const cards = document.querySelectorAll('.export-card');
    const setBusy = (busy) => cards.forEach(c => { c.disabled = busy; });
    if (card) card.setAttribute('aria-busy', 'true');
    setBusy(true);
    setExportStatus('Preparing the Excel file');

    try {
        const portfolio = typeof getPortfolio === 'function' ? getPortfolio() : [];
        if (portfolio.length === 0 && !window.currentUser) {
            setExportStatus('Your watchlist is empty. Add instruments before exporting.', true);
            return;
        }

        const fetchFn = window.authFetch || fetch;
        const response = await fetchFn(`${API_URL}/api/export/portfolio`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ period, stocks: portfolio })
        });

        if (!response.ok) {
            let errData = null;
            try { errData = await response.json(); } catch (e) { errData = null; }
            const readable = window.WolfeeApiErrors
                ? window.WolfeeApiErrors.readableApiError(errData, 'Export failed.').message
                : 'Export failed.';
            throw new Error(readable);
        }

        const blob = await response.blob();
        const url = window.URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `portfolio_${period}.xlsx`;
        document.body.appendChild(a);
        a.click();
        a.remove();
        window.URL.revokeObjectURL(url);

        setExportStatus('Downloaded.');
        setTimeout(() => {
            setExportStatus('');
            if (typeof closeExportModal === 'function') closeExportModal();
        }, 1500);
    } catch (error) {
        console.error('Export error:', error);
        const detail = typeof error.message === 'string' && error.message ? error.message : 'The export file could not be created.';
        setExportStatus(`${detail} Try again in a moment.`, true);
    } finally {
        if (card) card.removeAttribute('aria-busy');
        setBusy(false);
    }
}

// Ensure DOM is ready
document.addEventListener('DOMContentLoaded', () => {
    init();
});
