/**
 * Which tabs need a signed-in user, and the link (#hash) for each tab.
 * Pure functions: js/member-tabs.js applies them to the page.
 *
 * Tab ids are the ones switchTab() takes: "ledger" is the Portfolio tab and
 * "portfolio" is the Watchlist tab (historical names).
 */

export const MEMBER_TABS = Object.freeze(['ledger', 'portfolio']);

const TAB_HASHES = Object.freeze({
    market: '#market',
    opportunities: '#opportunities',
    ledger: '#portfolio',
    portfolio: '#watchlist',
});

export function isMemberTab(tab) {
    return MEMBER_TABS.includes(tab);
}

/** "#watchlist" -> "portfolio"; null for an unknown or empty hash. */
export function tabForHash(hash) {
    if (typeof hash !== 'string') return null;
    const key = hash.trim().toLowerCase();
    const found = Object.entries(TAB_HASHES).find(([, value]) => value === key);
    return found ? found[0] : null;
}

export function hashForTab(tab) {
    return TAB_HASHES[tab] || null;
}

/**
 * Where a request for `tab` lands. A member tab asked for while signed out
 * stays on the current tab (or Market) and needs the sign-in prompt.
 */
export function resolveTab(tab, signedIn, fallback = 'market') {
    if (!Object.prototype.hasOwnProperty.call(TAB_HASHES, tab)) return { tab: fallback, needsSignIn: false };
    if (isMemberTab(tab) && !signedIn) {
        return { tab: isMemberTab(fallback) ? 'market' : fallback, needsSignIn: true };
    }
    return { tab, needsSignIn: false };
}

/** The sign-in prompt's subtitle for a member tab. */
export function signInReason(tab) {
    if (tab === 'ledger') return 'Sign in to see your portfolio.';
    if (tab === 'portfolio') return 'Sign in to see your watchlist.';
    return 'Sign in to sync your watchlist across devices.';
}
