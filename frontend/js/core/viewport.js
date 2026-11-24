/**
 * On-screen keyboard detection from the visual viewport.
 * Zoom is factored out: pinching shrinks the visual viewport too, but
 * height * scale stays at the layout height.
 */

export const KEYBOARD_MIN_PX = 150;

/**
 * @param {number} layoutHeight window.innerHeight
 * @param {{ height: number, scale: number } | null | undefined} visual window.visualViewport
 * @returns {boolean}
 */
export function isKeyboardOpen(layoutHeight, visual) {
    if (!visual) return false;
    return layoutHeight - visual.height * visual.scale > KEYBOARD_MIN_PX;
}
