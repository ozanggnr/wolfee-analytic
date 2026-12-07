import { test } from 'node:test';
import assert from 'node:assert/strict';

import { MEMBER_TABS, isMemberTab, tabForHash, hashForTab, resolveTab, signInReason } from '../js/core/tab-access.js';

test('Portfolio and Watchlist are the signed-in tabs', () => {
    assert.deepEqual([...MEMBER_TABS], ['ledger', 'portfolio']);
    assert.equal(isMemberTab('ledger'), true);
    assert.equal(isMemberTab('portfolio'), true);
    assert.equal(isMemberTab('market'), false);
    assert.equal(isMemberTab('opportunities'), false);
});

test('links name the tab the user sees', () => {
    assert.equal(tabForHash('#portfolio'), 'ledger');
    assert.equal(tabForHash('#Watchlist'), 'portfolio');
    assert.equal(tabForHash('#market'), 'market');
    assert.equal(tabForHash('#nope'), null);
    assert.equal(tabForHash(''), null);
    assert.equal(hashForTab('ledger'), '#portfolio');
    assert.equal(hashForTab('portfolio'), '#watchlist');
});

test('a member tab opened while signed out asks for sign-in and stays off it', () => {
    assert.deepEqual(resolveTab('ledger', false), { tab: 'market', needsSignIn: true });
    assert.deepEqual(resolveTab('portfolio', false, 'opportunities'), { tab: 'opportunities', needsSignIn: true });
    assert.deepEqual(resolveTab('portfolio', false, 'ledger'), { tab: 'market', needsSignIn: true });
    assert.deepEqual(resolveTab('ledger', true), { tab: 'ledger', needsSignIn: false });
    assert.deepEqual(resolveTab('market', false), { tab: 'market', needsSignIn: false });
    assert.deepEqual(resolveTab('bogus', true), { tab: 'market', needsSignIn: false });
});

test('the prompt says what signing in opens', () => {
    assert.equal(signInReason('ledger'), 'Sign in to see your portfolio.');
    assert.equal(signInReason('portfolio'), 'Sign in to see your watchlist.');
});
