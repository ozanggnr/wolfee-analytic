// Bridge for the existing non-module scripts (ui.js, main.js, portfolio.js),
// which cannot use `import`. New code imports from ./safe-html.js directly.
// The ?v= stamps follow the asset version in index.html; bump them together so
// browsers do not keep a cached copy of a changed module.
import { escapeHTML, isValidSymbol, aiTextToHTML } from './safe-html.js?v=16.6';
import * as fields from './market-fields.js?v=16.6';
import { readableApiError } from './api-errors.js?v=16.6';
import {
    priceTimeText, DATA_NOTICE, instrumentPath, chartPeriodsFor, analysisAvailable, chartErrorText,
    analysisErrorText, DEFAULT_CHART_PERIOD, noHistoryText,
} from './market-format.js?v=16.6';

window.WolfeeSafe = Object.freeze({ escapeHTML, isValidSymbol, aiTextToHTML });
window.WolfeeFields = Object.freeze({ ...fields });
window.WolfeeApiErrors = Object.freeze({ readableApiError });
window.WolfeeMarketFormat = Object.freeze({
    priceTimeText, DATA_NOTICE, instrumentPath, chartPeriodsFor, analysisAvailable, chartErrorText,
    analysisErrorText, DEFAULT_CHART_PERIOD, noHistoryText,
});
