/**
 * Hides the mobile tab bar while the on-screen keyboard is open
 * (css/base.css, .keyboard-open): some phones move fixed elements then.
 */

import { isKeyboardOpen } from './core/viewport.js?v=16.3';

const visual = window.visualViewport;

function update() {
    document.documentElement.classList.toggle('keyboard-open', isKeyboardOpen(window.innerHeight, visual));
}

if (visual) {
    visual.addEventListener('resize', update);
    window.addEventListener('orientationchange', update);
    update();
}
