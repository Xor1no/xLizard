// Headless Chrome/Edge end-to-end test for the interactive xLizard report.
// Usage: node tests/browser_e2e.mjs <absolute path to report.html>
import assert from 'node:assert/strict';
import { spawn, spawnSync } from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const reportPath = process.argv[2];
if (!reportPath) {
    console.error('usage: node tests/browser_e2e.mjs <report.html>');
    process.exit(2);
}

function findChrome() {
    const candidates = [];
    if (process.env.XLIZARD_CHROME) candidates.push(process.env.XLIZARD_CHROME);
    if (process.platform === 'win32') {
        candidates.push(
            'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
            'C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe',
            'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
            'C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe',
        );
    } else if (process.platform === 'darwin') {
        candidates.push(
            '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
            '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge',
        );
    }
    for (const candidate of candidates) {
        if (fs.existsSync(candidate)) return candidate;
    }
    for (const name of ['google-chrome', 'google-chrome-stable', 'chromium', 'chromium-browser', 'microsoft-edge']) {
        const found = spawnSync('which', [name], { encoding: 'utf8' });
        if (found.status === 0 && found.stdout.trim()) return found.stdout.trim();
    }
    throw new Error('Chrome/Chromium not found; set XLIZARD_CHROME to the executable');
}

function freePort() {
    return new Promise((resolve, reject) => {
        const server = net.createServer();
        server.on('error', reject);
        server.listen(0, '127.0.0.1', () => {
            const port = server.address().port;
            server.close(() => resolve(port));
        });
    });
}

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

async function waitForPage(port) {
    const deadline = Date.now() + 15000;
    while (Date.now() < deadline) {
        try {
            const response = await fetch(`http://127.0.0.1:${port}/json/list`);
            const targets = await response.json();
            const page = targets.find((target) => target.type === 'page' && target.webSocketDebuggerUrl);
            if (page) return page;
        } catch (error) {
            // browser is still starting
        }
        await sleep(120);
    }
    throw new Error('DevTools endpoint did not become available');
}

class CDP {
    constructor(url) {
        this.socket = new WebSocket(url);
        this.nextId = 1;
        this.pending = new Map();
        this.handlers = new Map();
        this.ready = new Promise((resolve, reject) => {
            this.socket.addEventListener('open', resolve, { once: true });
            this.socket.addEventListener('error', reject, { once: true });
        });
        this.socket.addEventListener('message', (event) => {
            const message = JSON.parse(event.data);
            if (message.id) {
                const pending = this.pending.get(message.id);
                if (!pending) return;
                this.pending.delete(message.id);
                if (message.error) pending.reject(new Error(JSON.stringify(message.error)));
                else pending.resolve(message.result);
            } else {
                const waiting = this.handlers.get(message.method) || [];
                waiting.slice().forEach((handler) => handler(message.params));
            }
        });
    }
    on(method, handler) {
        if (!this.handlers.has(method)) this.handlers.set(method, []);
        this.handlers.get(method).push(handler);
    }
    waitFor(method, timeout = 15000) {
        return new Promise((resolve, reject) => {
            const timer = setTimeout(() => reject(new Error(`timeout waiting for ${method}`)), timeout);
            const handler = (params) => {
                clearTimeout(timer);
                const list = this.handlers.get(method) || [];
                this.handlers.set(method, list.filter((item) => item !== handler));
                resolve(params);
            };
            this.on(method, handler);
        });
    }
    send(method, params = {}) {
        const id = this.nextId++;
        return new Promise((resolve, reject) => {
            this.pending.set(id, { resolve, reject });
            this.socket.send(JSON.stringify({ id, method, params }));
        });
    }
    async evaluate(expression) {
        const result = await this.send('Runtime.evaluate', {
            expression, returnByValue: true, awaitPromise: true,
        });
        if (result.exceptionDetails) {
            throw new Error('evaluation failed: ' + (result.exceptionDetails.exception?.description || result.exceptionDetails.text));
        }
        return result.result.value;
    }
    close() {
        try { this.socket.close(); } catch (error) { /* already closed */ }
    }
}

async function main() {
    const chrome = findChrome();
    const port = await freePort();
    const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'xlizard-e2e-'));
    const args = [
        '--headless=new', '--disable-gpu', '--no-first-run', '--no-default-browser-check',
        '--disable-background-networking', '--disable-extensions', '--disable-sync',
        '--metrics-recording-only', '--mute-audio', '--remote-allow-origins=*',
        `--remote-debugging-port=${port}`, `--user-data-dir=${profile}`,
    ];
    if (process.platform === 'linux') args.push('--no-sandbox');
    args.push('about:blank');
    const browser = spawn(chrome, args, { stdio: ['ignore', 'pipe', 'pipe'] });
    let browserErrors = '';
    browser.stderr.on('data', (chunk) => { browserErrors += chunk.toString(); });
    let client = null;
    try {
        const page = await waitForPage(port);
        client = new CDP(page.webSocketDebuggerUrl);
        await client.ready;
        const problems = [];
        client.on('Runtime.exceptionThrown', (params) => {
            const details = params.exceptionDetails;
            problems.push('exception: ' + (details.exception?.description || details.text));
        });
        client.on('Runtime.consoleAPICalled', (params) => {
            if (params.type === 'error') {
                problems.push('console.error: ' + params.args.map((a) => a.value ?? a.description ?? '').join(' '));
            }
        });
        client.on('Log.entryAdded', (params) => {
            if (params.entry.level === 'error') problems.push('log: ' + params.entry.text);
        });
        await client.send('Runtime.enable');
        await client.send('Page.enable');
        await client.send('Log.enable');
        await client.send('Emulation.setDeviceMetricsOverride', {
            width: 1200, height: 500, deviceScaleFactor: 1, mobile: false,
        });
        const loaded = client.waitFor('Page.loadEventFired');
        await client.send('Page.navigate', { url: pathToFileURL(path.resolve(reportPath)).href });
        await loaded;
        await sleep(350);

        const ready = await client.evaluate(`({
            files: XLIZARD_DATA.files.length,
            functions: XLIZARD_DATA.files.reduce(function(s,f){return s+f.functions.length;},0),
            canvases: Array.prototype.map.call(document.querySelectorAll('canvas'), function(c){return [c.width,c.height];}),
            initialRows: document.querySelectorAll('.file-content tbody tr').length,
            duck: document.querySelectorAll('.duck, #duckGameContainer').length,
            scripts: document.querySelectorAll('script').length,
            dataTheme: document.body.getAttribute('data-theme')
        })`);
        assert.equal(ready.files, 14);
        assert.equal(ready.functions, 547);
        assert.equal(ready.canvases.length, 5);
        assert.ok(ready.canvases.every(([w, h]) => w > 0 && h > 0), 'all charts must be drawn');
        assert.equal(ready.initialRows, 0, 'function rows must be rendered lazily');
        assert.equal(ready.duck, 0, 'duck game must be removed');
        assert.equal(ready.scripts, 2);
        assert.equal(await client.evaluate(`document.querySelectorAll('svg,img').length`), 0,
            'hostile function/filename text must not create DOM elements');
        assert.equal(await client.evaluate(`getComputedStyle(document.getElementById('reportSearch')).display`), 'none',
            'search must be hidden on the initial Dashboard tab');

        const clickTab = async (id) => {
            await client.evaluate(`document.querySelector('.nav-item[data-tab="${id}"]').click()`);
        };
        await clickTab('advancedTab');
        assert.notEqual(await client.evaluate(`getComputedStyle(document.getElementById('reportSearch')).display`), 'none',
            'search must be visible on Advanced');
        await clickTab('filesTab');
        assert.equal(await client.evaluate(`document.getElementById('filesTab').classList.contains('active')`), true);
        assert.equal(await client.evaluate(`document.getElementById('dashboardTab').classList.contains('active')`), false);
        assert.notEqual(await client.evaluate(`getComputedStyle(document.getElementById('reportSearch')).display`), 'none',
            'search must be visible on Files');

        const firstExpand = await client.evaluate(`(function(){
            var h=document.querySelector('.file-card .file-header'); h.click(); return true;
        })()`);
        assert.equal(firstExpand, true);
        await sleep(60);
        assert.equal(await client.evaluate(`document.querySelectorAll('.file-card .file-content.expanded tbody tr').length`), 8);

        const bigExpand = await client.evaluate(`(function(){
            var card=document.querySelector('.file-card[data-file-index="12"]');
            card.querySelector('.file-header').click(); return true;
        })()`);
        assert.equal(bigExpand, true);
        await sleep(60);
        assert.equal(await client.evaluate(`document.querySelectorAll('.file-card[data-file-index="12"] tbody tr').length`), 200);
        let moreText = await client.evaluate(`document.querySelector('.file-card[data-file-index="12"] [data-table-host] button').textContent`);
        assert.match(moreText, /250 remaining/);
        await client.evaluate(`document.querySelector('.file-card[data-file-index="12"] [data-table-host] button').click()`);
        assert.equal(await client.evaluate(`document.querySelectorAll('.file-card[data-file-index="12"] tbody tr').length`), 400);
        await client.evaluate(`document.querySelector('.file-card[data-file-index="12"] [data-table-host] button').click()`);
        assert.equal(await client.evaluate(`document.querySelectorAll('.file-card[data-file-index="12"] tbody tr').length`), 450);
        assert.equal(await client.evaluate(`document.querySelectorAll('.file-card[data-file-index="12"] [data-table-host] button').length`), 0);
        await client.evaluate(`document.querySelector('.file-card[data-file-index="12"] .file-header').click()`);

        async function search(term) {
            await client.evaluate(`(function(){
                var input=document.getElementById('searchInput');
                input.value=${JSON.stringify(term)};
                input.dispatchEvent(new Event('input',{bubbles:true}));
            })()`);
            await sleep(320);
        }
        await search('svg');
        let hostile = await client.evaluate(`({
            status: document.getElementById('searchStatus').textContent,
            injected: document.querySelectorAll('svg,img').length,
            hits: document.querySelectorAll('tr.search-hit').length,
            marks: Array.prototype.map.call(document.querySelectorAll('tr.search-hit mark.search-mark'), function(m){return m.textContent;}),
            xss: document.body.dataset.xss || null
        })`);
        assert.equal(hostile.status, '1 of 14 files, 1 of 547 functions');
        assert.equal(hostile.injected, 0, 'search highlighting must not turn hostile text into elements');
        assert.equal(hostile.hits, 1);
        assert.deepEqual(hostile.marks, ['svg']);
        assert.equal(hostile.xss, null);
        await client.evaluate(`document.getElementById('clearSearch').click()`);

        await search('needle');
        await sleep(500);
        let state = await client.evaluate(`({
            status: document.getElementById('searchStatus').textContent,
            visibleCards: Array.prototype.filter.call(document.querySelectorAll('.file-card'), function(c){return c.style.display!=='none';}).length,
            visibleGroups: Array.prototype.filter.call(document.querySelectorAll('.directory-group'), function(g){return g.style.display!=='none';}).length,
            expanded: Array.prototype.filter.call(document.querySelectorAll('.file-card'), function(c){
                return c.style.display !== 'none' && c.querySelector('.file-content').classList.contains('expanded');
            }).length,
            hits: document.querySelectorAll('tr.search-hit').length,
            dim: document.querySelectorAll('tr.search-dim').length,
            marks: Array.prototype.map.call(document.querySelectorAll('tr.search-hit .function-name mark.search-mark'), function(m){return m.textContent;}),
            fileNameMarks: document.querySelectorAll('.file-name mark.search-mark').length,
            scrollY: window.scrollY,
            hitRect: (function(){var r=document.querySelector('tr.search-hit').getBoundingClientRect();return {top:r.top,bottom:r.bottom};})(),
            clearVisible: document.getElementById('clearSearch').style.display
        })`);
        assert.equal(state.status, '1 of 14 files, 1 of 547 functions');
        assert.equal(state.visibleCards, 1);
        assert.equal(state.visibleGroups, 1);
        assert.equal(state.expanded, 1);
        assert.equal(state.hits, 1);
        assert.equal(state.dim, 7, 'other functions in the matched file must be dimmed');
        assert.deepEqual(state.marks, ['needle']);
        assert.equal(state.fileNameMarks, 0);
        assert.ok(state.scrollY > 0, 'search must scroll to the first match');
        assert.ok(state.hitRect.top < 500 && state.hitRect.bottom > 0, 'matched row must be inside the viewport');
        assert.equal(state.clearVisible, 'inline-flex');

        await client.evaluate(`document.getElementById('clearSearch').click()`);
        state = await client.evaluate(`({
            status: document.getElementById('searchStatus').textContent,
            visibleCards: Array.prototype.filter.call(document.querySelectorAll('.file-card'), function(c){return c.style.display!=='none';}).length,
            expanded: Array.prototype.map.call(document.querySelectorAll('.file-card'), function(c){return c.querySelector('.file-content').classList.contains('expanded');}),
            marks: document.querySelectorAll('mark.search-mark').length,
            hits: document.querySelectorAll('.search-hit, .search-dim').length,
            firstRows: document.querySelectorAll('.file-card[data-file-index="0"] tbody tr').length,
            bigRows: document.querySelectorAll('.file-card[data-file-index="12"] tbody tr').length
        })`);
        assert.equal(state.status, '');
        assert.equal(state.visibleCards, 14);
        assert.equal(state.expanded.filter(Boolean).length, 1, 'only the initially expanded file must remain expanded');
        assert.equal(state.expanded[0], true);
        assert.equal(state.marks, 0);
        assert.equal(state.hits, 0);
        assert.equal(state.firstRows, 8);
        assert.equal(state.bigRows, 0, 'collapsed files must release their rows');

        await search('mod_11');
        state = await client.evaluate(`({
            status: document.getElementById('searchStatus').textContent,
            visibleCards: Array.prototype.filter.call(document.querySelectorAll('.file-card'), function(c){return c.style.display!=='none';}).length,
            hits: document.querySelectorAll('tr.search-hit').length,
            dim: document.querySelectorAll('tr.search-dim').length,
            marks: Array.prototype.map.call(document.querySelectorAll('mark.search-mark'), function(m){return m.textContent.toLowerCase();}),
            fileNameMark: document.querySelector('.file-card:not([style*="display: none"]) .file-name mark.search-mark') !== null
        })`);
        assert.equal(state.status, '1 of 14 files, 8 of 547 functions');
        assert.equal(state.visibleCards, 1);
        assert.equal(state.hits, 8);
        assert.equal(state.dim, 0);
        assert.ok(state.marks.length >= 9);
        assert.ok(state.marks.every((text) => text === 'mod_11'));
        assert.equal(state.fileNameMark, true);
        await client.evaluate(`document.getElementById('clearSearch').click()`);

        await search('zzzz_no_such_function');
        state = await client.evaluate(`({
            status: document.getElementById('searchStatus').textContent,
            visibleCards: Array.prototype.filter.call(document.querySelectorAll('.file-card'), function(c){return c.style.display!=='none';}).length,
            visibleGroups: Array.prototype.filter.call(document.querySelectorAll('.directory-group'), function(g){return g.style.display!=='none';}).length
        })`);
        assert.equal(state.status, '0 of 14 files, 0 of 547 functions');
        assert.equal(state.visibleCards, 0);
        assert.equal(state.visibleGroups, 0);
        await client.evaluate(`document.getElementById('clearSearch').click()`);

        assert.equal(await client.evaluate(`document.body.getAttribute('data-theme')`), 'dark');
        await client.evaluate(`document.getElementById('themeToggle').click()`);
        assert.equal(await client.evaluate(`document.body.getAttribute('data-theme')`), 'light');
        assert.ok(await client.evaluate(`Array.prototype.every.call(document.querySelectorAll('canvas'), function(c){return c.width>0 && c.height>0;})`));
        await client.evaluate(`document.getElementById('themeToggle').click()`);
        assert.equal(await client.evaluate(`document.body.getAttribute('data-theme')`), 'dark');
        await clickTab('dashboardTab');
        await sleep(100);
        assert.equal(await client.evaluate(`document.getElementById('dashboardTab').classList.contains('active')`), true);
        assert.ok(await client.evaluate(`Array.prototype.every.call(document.querySelectorAll('canvas'), function(c){return c.width>0 && c.height>0;})`));
        assert.equal(await client.evaluate(`getComputedStyle(document.getElementById('reportSearch')).display`), 'none',
            'search must be hidden again after returning to Dashboard');

        await sleep(100);
        assert.deepEqual(problems, [], 'browser reported JS errors: ' + problems.join('; '));
        console.log(JSON.stringify({
            ok: true, files: ready.files, functions: ready.functions,
            charts: ready.canvases.length, search: 'highlight, counters, scroll, dimming, restore',
            lazyRows: true,
        }));
    } catch (error) {
        console.error(error && error.stack ? error.stack : String(error));
        if (browserErrors) console.error('browser stderr tail:', browserErrors.slice(-2000));
        process.exitCode = 1;
    } finally {
        if (client) client.close();
        try { browser.kill(); } catch (error) { /* already gone */ }
        await sleep(250);
        try { fs.rmSync(profile, { recursive: true, force: true, maxRetries: 6, retryDelay: 150 }); } catch (error) { /* temp cleanup best effort */ }
    }
}

await main();
