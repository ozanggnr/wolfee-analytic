import { test } from 'node:test';
import assert from 'node:assert/strict';

import { isKeyboardOpen } from '../js/core/viewport.js';

test('a keyboard that covers part of the screen counts as open', () => {
    assert.equal(isKeyboardOpen(844, { height: 508, scale: 1 }), true);
});

test('no keyboard, and browser toolbars alone, count as closed', () => {
    assert.equal(isKeyboardOpen(844, { height: 844, scale: 1 }), false);
    assert.equal(isKeyboardOpen(844, { height: 760, scale: 1 }), false);
});

test('pinch zoom is not mistaken for a keyboard', () => {
    assert.equal(isKeyboardOpen(844, { height: 422, scale: 2 }), false);
});

test('browsers without visualViewport keep the tab bar', () => {
    assert.equal(isKeyboardOpen(844, null), false);
    assert.equal(isKeyboardOpen(844, undefined), false);
});
