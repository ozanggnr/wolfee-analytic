/**
 * Portfolio and Watchlist are for signed-in users. Signed out, their tabs and
 * nav items are hidden; a link to them (#portfolio, #watchlist) or any other
 * request for them shows the sign-in prompt, and the tab opens after sign-in.
 * Each tab switch writes its link to the address bar.
 */

import { isMemberTab, tabForHash, hashForTab, resolveTab, signInReason } from './core/tab-access.js?v=16.8';

const MEMBER_BUTTONS = ['tab-ledger', 'tab-ledger-m', 'tab-portfolio', 'tab-portfolio-m'];

let currentTab = 'market';
let pendingTab = null;   // a member tab asked for while signed out

function signedIn() {
    return Boolean(window.currentUser);
}

function showMemberTabs(visible) {
    MEMBER_BUTTONS.forEach((id) => {
        const button = document.getElementById(id);
        if (button) button.hidden = !visible;
    });
    document.body.classList.toggle('is-signed-out', !visible);
}

function writeHash(tab) {
    const hash = hashForTab(tab);
    if (!hash || window.location.hash === hash) return;
    try { history.replaceState(null, '', hash); } catch (err) { /* file:// or sandbox: no link update */ }
}

function promptSignIn(tab) {
    pendingTab = tab;
    if (typeof window.openAuthModal !== 'function') return;
    window.openAuthModal('login');
    const subtitle = document.getElementById('auth-modal-subtitle');
    if (subtitle) subtitle.textContent = signInReason(tab);
}

function wrapSwitchTab() {
    const original = window.switchTab;
    if (typeof original !== 'function' || original.memberAware) return;
    const guarded = function (tab, ...rest) {
        const { tab: target, needsSignIn } = resolveTab(tab, signedIn(), currentTab);
        if (needsSignIn) {
            if (target !== currentTab) { currentTab = target; original.call(this, target, ...rest); writeHash(target); }
            promptSignIn(tab);
            return;
        }
        currentTab = target;
        original.call(this, target, ...rest);
        writeHash(target);
    };
    guarded.memberAware = true;
    window.switchTab = guarded;
}

function onAuthChanged(event) {
    const user = event && event.detail ? event.detail.user : window.currentUser;
    showMemberTabs(Boolean(user));
    if (user && pendingTab) {
        const tab = pendingTab;
        pendingTab = null;
        window.switchTab(tab);
        return;
    }
    if (!user && isMemberTab(currentTab)) window.switchTab('market');
}

function openFromHash() {
    const tab = tabForHash(window.location.hash);
    if (tab && tab !== currentTab) window.switchTab(tab);
}

function start() {
    wrapSwitchTab();
    showMemberTabs(signedIn());
    document.addEventListener('wolfee_auth_changed', onAuthChanged);
    window.addEventListener('hashchange', openFromHash);
    openFromHash();
}

start();
