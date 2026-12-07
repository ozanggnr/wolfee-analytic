// The module graph loaded by index.html: every relative import must name an
// export its target has, and every import must carry the page's asset version.
// A module imported without the version stamp is fetched at its bare URL, so a
// browser can keep serving an old cached copy that lacks a new export (the
// v16.5 "does not provide an export named 'MARKET_EXCHANGES'" outage).

import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, existsSync } from 'node:fs';
import { dirname, join, resolve, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const html = readFileSync(join(ROOT, 'index.html'), 'utf8');

function assetVersion() {
    const versions = new Set([...html.matchAll(/\?v=([\d.]+)/g)].map((m) => m[1]));
    assert.equal(versions.size, 1, `index.html uses several asset versions: ${[...versions].join(', ')}`);
    return [...versions][0];
}

function entryModules() {
    return [...html.matchAll(/<script type="module" src="([^"?]+)(\?v=[^"]*)?"/g)].map((m) => join(ROOT, m[1]));
}

function stripComments(source) {
    return source.replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '');
}

/** Names a module exports; `*` re-exports are followed. */
function exportsOf(file, seen = new Set()) {
    if (seen.has(file)) return new Set();
    seen.add(file);
    const source = stripComments(readFileSync(file, 'utf8'));
    const names = new Set();
    for (const m of source.matchAll(/export\s+(?:async\s+)?(?:function\*?|const|let|var|class)\s+([A-Za-z_$][\w$]*)/g)) names.add(m[1]);
    for (const m of source.matchAll(/export\s*\{([^}]*)\}/g)) {
        for (const part of m[1].split(',')) {
            const name = part.trim().split(/\s+as\s+/).pop().trim();
            if (name) names.add(name);
        }
    }
    for (const m of source.matchAll(/export\s*\*\s*from\s*'([^']+)'/g)) {
        for (const name of exportsOf(resolve(dirname(file), m[1].split('?')[0]), seen)) names.add(name);
    }
    if (/export\s+default\b/.test(source)) names.add('default');
    return names;
}

/** Static imports of a module: the specifier and the names asked for (none for a namespace or bare import). */
function importsOf(file) {
    const source = stripComments(readFileSync(file, 'utf8'));
    const found = [];
    for (const m of source.matchAll(/import\s+([\s\S]*?)\s+from\s+'([^']+)'/g)) {
        const clause = m[1].trim();
        const named = /\{([\s\S]*)\}/.exec(clause);
        const names = named
            ? named[1].split(',').map((p) => p.trim().split(/\s+as\s+/)[0].trim()).filter(Boolean)
            : [];
        if (!named && !clause.startsWith('*')) names.push('default');
        found.push({ specifier: m[2], names });
    }
    for (const m of source.matchAll(/import\s*'([^']+)'/g)) found.push({ specifier: m[1], names: [] });
    for (const m of source.matchAll(/export\s*(?:\*|\{[^}]*\})\s*from\s*'([^']+)'/g)) found.push({ specifier: m[1], names: [] });
    return found;
}

function walkGraph() {
    const modules = new Map();   // file -> imports
    const queue = entryModules();
    while (queue.length > 0) {
        const file = queue.shift();
        if (modules.has(file)) continue;
        assert.ok(existsSync(file), `module not found: ${relative(ROOT, file)}`);
        const imports = importsOf(file);
        modules.set(file, imports);
        for (const { specifier } of imports) {
            if (specifier.startsWith('.')) queue.push(resolve(dirname(file), specifier.split('?')[0]));
        }
    }
    return modules;
}

test('index.html loads a module graph of the expected size', () => {
    assert.ok(walkGraph().size >= 10);
});

test('every relative import carries the page asset version, so no stale copy is served', () => {
    const version = assetVersion();
    const missing = [];
    for (const [file, imports] of walkGraph()) {
        for (const { specifier } of imports) {
            if (specifier.startsWith('.') && !specifier.endsWith(`?v=${version}`)) {
                missing.push(`${relative(ROOT, file)} -> ${specifier}`);
            }
        }
    }
    assert.deepEqual(missing, [], `imports without ?v=${version}`);
});

test('no module imports a name its target does not export', () => {
    const missing = [];
    for (const [file, imports] of walkGraph()) {
        for (const { specifier, names } of imports) {
            if (!specifier.startsWith('.')) continue;
            const exported = exportsOf(resolve(dirname(file), specifier.split('?')[0]));
            for (const name of names) {
                if (!exported.has(name)) missing.push(`${relative(ROOT, file)} imports ${name} from ${specifier}`);
            }
        }
    }
    assert.deepEqual(missing, []);
});

test('the export check sees a real export and rejects a missing one', () => {
    const exported = exportsOf(join(ROOT, 'js/core/ledger-format.js'));
    assert.ok(exported.has('MARKET_EXCHANGES'));
    assert.ok(!exported.has('NO_SUCH_EXPORT'));
});
