let currentChartSymbol = null;
let currentChartCategory = null;
let chartRequest = 0;              // only the latest request draws   // market item category, sent on every chart request (§8.5)

/** Writes a loading or empty message into the chart area. */
function setChartMessage(chartEl, text, isError = false) {
    chartEl.replaceChildren();
    const message = document.createElement('div');
    message.className = isError ? 'chart-message is-empty' : 'chart-message';
    if (!isError) message.setAttribute('role', 'status');
    message.textContent = text;
    chartEl.appendChild(message);
}

function chartPath(symbol, period, category) {
    const M = window.WolfeeMarketFormat;
    return M ? M.instrumentPath('/api/chart', symbol, category, period)
        : `/api/chart/${encodeURIComponent(symbol)}/${encodeURIComponent(period)}`;
}

async function loadChart(symbol, period, category = currentChartCategory) {
    const chartEl = document.getElementById('stockChart');
    if (window.Plotly) Plotly.purge(chartEl);
    setChartMessage(chartEl, 'Loading chart');
    currentChartSymbol = symbol;
    currentChartCategory = category || null;
    const request = ++chartRequest;

    // Only the periods the category stores are offered: crypto and gold have
    // daily bars only, so 1 Day is hidden for them (§8.5)
    const M = window.WolfeeMarketFormat;
    const offered = M ? new Set(M.chartPeriodsFor(currentChartCategory).map(p => p.value)) : null;
    document.querySelectorAll('.chart-controls button[data-period]').forEach(b => {
        b.hidden = Boolean(currentChartCategory) && offered !== null && !offered.has(b.dataset.period);
        b.classList.toggle('active', b.dataset.period === period);
        b.setAttribute('aria-pressed', String(b.dataset.period === period));
    });

    try {
        const res = await fetch(`${API_URL}${chartPath(symbol, period, currentChartCategory)}`);
        let data = null;
        try { data = await res.json(); } catch (err) { data = null; }
        if (!res.ok) {
            if (request !== chartRequest) return;
            setChartMessage(chartEl, chartFailureText(res.status, data, currentChartCategory), true);
            return;
        }
        if (request !== chartRequest) return;

        // Drawn as a line of closes for every category; gold is close-only
        // (close_only: true, open/high/low null), which the line never needs.
        // A bar without a close is skipped.
        const points = ((data && data.history) || []).filter(d => d && d.time && typeof d.close === 'number' && Number.isFinite(d.close));
        if (points.length === 0) {
            const M = window.WolfeeMarketFormat;
            setChartMessage(chartEl, M ? M.noHistoryText(currentChartCategory) : 'No price history yet for this period', true);
            return;
        }

        renderLineChart(chartEl, points);
    } catch(e) {
        if (request !== chartRequest) return;
        setChartMessage(chartEl, 'Chart data is not available for this period.', true);
    }
}

/** Clear text for a failed chart request (404 empty, 409 ambiguous, 422 intraday). */
function chartFailureText(status, body, category) {
    const M = window.WolfeeMarketFormat;
    return M ? M.chartErrorText(status, body, category) : 'Chart data is not available for this period.';
}

/** Reads a design token from tokens.css, so the chart follows the palette. */
function chartToken(name) {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

/** Closing prices as one blue line over a light blue area. */
function renderLineChart(chartEl, points) {
    const axisFont = { family: chartToken('--font-numeric'), size: 11, color: chartToken('--chart-axis') };
    const closes = points.map(d => d.close);
    const low = Math.min(...closes);
    const high = Math.max(...closes);
    const pad = (high - low) * 0.08 || high * 0.01;

    const trace = {
        x: points.map(d => d.time),
        y: closes,
        type: 'scatter',
        mode: 'lines',
        line: { color: chartToken('--chart-line'), width: 2 },
        fill: 'tozeroy',
        fillcolor: chartToken('--chart-area'),
        hovertemplate: '%{x}<br>%{y:.2f}<extra></extra>'
    };

    const layout = {
        dragmode: false,
        margin: { r: 12, t: 12, b: 36, l: 56 },
        showlegend: false,
        xaxis: {
            type: 'date',
            rangeslider: { visible: false },
            showgrid: false,
            linecolor: chartToken('--chart-grid'),
            tickfont: axisFont
        },
        yaxis: {
            type: 'linear',
            range: [low - pad, high + pad],
            gridcolor: chartToken('--chart-grid'),
            zeroline: false,
            tickfont: axisFont
        },
        hoverlabel: { font: { family: chartToken('--font-numeric') } },
        paper_bgcolor: chartToken('--color-surface'),
        plot_bgcolor: chartToken('--color-surface'),
        font: { family: chartToken('--font-sans'), color: chartToken('--color-text') }
    };

    chartEl.replaceChildren();
    Plotly.newPlot(chartEl, [trace], layout, { responsive: true, displayModeBar: false });
}

window.updateChart = function(period) {
    const symbolToLoad = currentChartSymbol || (typeof currentSymbol !== 'undefined' ? currentSymbol : null);
    if (symbolToLoad) loadChart(symbolToLoad, period);
}
