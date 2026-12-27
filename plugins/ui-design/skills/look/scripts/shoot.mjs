#!/usr/bin/env node
// Pictures of real pages at desktop and phone width, light and dark, with a report.json.
// Opens only the pages it is given; never signs in, sends a form or installs anything.
import { execFileSync } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, statSync, unlinkSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { tmpdir } from 'node:os';
import { basename, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { parseArgs } from 'node:util';

const HELP = `Usage: shoot.mjs TARGET... [options]

TARGET is an http or https URL, or a local file (path or file: URL).
Each one gets a full-page PNG at 1440 and 390 px wide, light and dark, and report.json.

Options:
  --out DIR               folder to write to (default: a new temporary folder, printed)
  --dark-class NAME       add this class to the root element before the dark picture
  --dark-attr NAME=VALUE  set this attribute on the root element before the dark picture
  --wait MS               wait this long after the page has loaded (default 0, at most 600000)
  --timeout MS            limit for loading, reading and picturing a page (default 30000, at most 600000)
  --help                  show this text

Exit codes:
  0  every page was pictured
  1  a page did not load, or answered 400 or more
  2  bad arguments or a missing file
  3  Playwright or its browser is missing
`;
const INSTALL = 'npm i -D playwright && npx playwright install chromium';
const VIEWPORTS = [{ width: 1440, height: 900 }, { width: 390, height: 844 }];
const SCHEMES = ['light', 'dark'];
const MAX_HEIGHT = 10000;
const MAX_MS = 600000;
const TOOL = 'ui-design/shoot'; // marks the report.json that a later run may replace
const SAME = 'dark: same picture as light';
const HINT = '(set the theme with --dark-class or --dark-attr)';
const PICTURE_NAME = /^\d{2,}-[a-z0-9-]+-\d+-(light|dark)\.png$/;

function fail(code, message) {
  process.stderr.write(`shoot: ${message}\n`);
  process.exit(code);
}

function number(name, value, min) {
  const n = Number(value);
  if (!/^\d+$/.test(value) || n < min || n > MAX_MS) {
    fail(2, `--${name} needs a number of milliseconds, ${min} to ${MAX_MS}`);
  }
  return n;
}

function address(target) {
  const isFile = (path) => existsSync(path) && statSync(path).isFile();
  if (isFile(target)) return pathToFileURL(resolve(target)).href;
  const scheme = /^([a-z][a-z0-9+.-]*):/i.exec(target)?.[1].toLowerCase();
  if (!scheme) fail(2, `no such file: ${target}`);
  if (!['http', 'https', 'file'].includes(scheme)) {
    fail(2, `only http, https and local files can be pictured, not: ${target}`);
  }
  let url;
  try {
    url = new URL(target);
    if (scheme === 'file' && !isFile(fileURLToPath(url))) fail(2, `no such file: ${target}`);
  } catch {
    fail(2, `not a valid URL: ${target}`);
  }
  return url.href;
}

function readArguments() {
  let parsed;
  try {
    const string = { type: 'string' };
    parsed = parseArgs({
      allowPositionals: true,
      options: {
        out: string, 'dark-class': string, 'dark-attr': string, wait: string, timeout: string,
        help: { type: 'boolean' },
      },
    });
  } catch (error) {
    fail(2, `${error.message} (see --help)`);
  }
  const { values, positionals } = parsed;
  if (values.help) {
    process.stdout.write(HELP);
    process.exit(0);
  }
  if (!positionals.length) fail(2, 'no page given (see --help)');

  const darkClass = values['dark-class'];
  const darkAttr = values['dark-attr'];
  if (darkClass !== undefined && darkAttr !== undefined) fail(2, 'give --dark-class or --dark-attr, not both');
  if (darkClass !== undefined && !/^\S+$/.test(darkClass)) fail(2, '--dark-class needs one class name');
  const attribute = darkAttr === undefined ? null : /^([A-Za-z_:][\w.:-]*)=(.*)$/.exec(darkAttr);
  if (darkAttr !== undefined && !attribute) fail(2, '--dark-attr needs NAME=VALUE');

  return {
    pages: positionals.map((target) => ({ target, url: address(target) })),
    out: values.out,
    dark: { className: darkClass ?? null, attribute: attribute && [attribute[1], attribute[2]] },
    wait: number('wait', values.wait ?? '0', 0),
    timeout: number('timeout', values.timeout ?? '30000', 1),
  };
}

// The project's Playwright, then the global one, then whatever Node resolves from here.
function findPlaywright() {
  const names = ['playwright', '@playwright/test', 'playwright-core'];
  const load = (require, ids) => {
    for (const id of ids) {
      try {
        const found = require(id);
        if (found.chromium) return found.chromium;
      } catch { /* not here */ }
    }
    return null;
  };
  const fromProject = load(createRequire(join(process.cwd(), 'noop.js')), names);
  if (fromProject) return fromProject;
  const require = createRequire(import.meta.url);
  try {
    const root = execFileSync('npm', ['root', '-g'], { stdio: ['ignore', 'pipe', 'ignore'], timeout: 20000 })
      .toString().trim();
    const fromGlobal = load(require, names.map((name) => join(root, name)));
    if (fromGlobal) return fromGlobal;
  } catch { /* no npm */ }
  return load(require, names);
}

async function launch() {
  const chromium = findPlaywright();
  if (!chromium) fail(3, `Playwright is missing. Install it with: ${INSTALL}`);
  let reason;
  for (const options of [{}, { channel: 'chrome' }]) {
    try {
      return await chromium.launch(options);
    } catch (error) {
      reason ??= error.message.split('\n')[0];
    }
  }
  return fail(3, `no browser to start (${reason}). Install it with: ${INSTALL}`);
}

function slug(url) {
  const { protocol, host, pathname } = new URL(url);
  const text = protocol === 'file:'
    ? basename(fileURLToPath(url)).replace(/\.html?$/i, '')
    : host + pathname;
  return text.toLowerCase().replace(/[^a-z0-9]+/g, '-').slice(0, 50).replace(/^-|-$/g, '') || 'page';
}

// A page that blocks its main thread never answers, so every call into it has the time limit.
function within(promise, ms) {
  let timer;
  const late = new Promise((_, reject) => {
    timer = setTimeout(() => reject(new Error(`the page did not answer in ${ms} ms`)), ms);
  });
  return Promise.race([promise, late]).finally(() => clearTimeout(timer));
}

// Removes the pictures that the last report in a reused folder names, and that report. Nothing else.
// A report.json that this command did not write stops the run.
function removeLastRun(out) {
  const report = join(out, 'report.json');
  if (!existsSync(report)) return;
  let last;
  try {
    last = JSON.parse(readFileSync(report, 'utf8'));
  } catch (error) {
    if (!(error instanceof SyntaxError)) throw error;
  }
  if (last?.tool !== TOOL) throw new Error(`${report} is not a report of this command; choose another --out`);
  for (const file of [last.pictures].flat().map((p) => p?.file)) {
    if (!PICTURE_NAME.test(file ?? '') || !existsSync(join(out, file))) continue;
    unlinkSync(join(out, file));
  }
  unlinkSync(report);
}

// Runs in the page.
function isIconSheet() {
  return Boolean(document.querySelector('meta[name="ui-design-sheet"]'));
}

// Runs in the page.
function setDark({ className, attribute }) {
  if (className) document.documentElement.classList.add(className);
  if (attribute) document.documentElement.setAttribute(...attribute);
}

// Runs in the page. Lazy images and reveal-on-scroll content appear only once the page has been there.
async function scrollThrough(limit) {
  const pause = () => new Promise((done) => requestAnimationFrame(() => setTimeout(done, 100)));
  const height = () => Math.min(document.documentElement.scrollHeight, limit);
  for (let top = innerHeight; top < height(); top += innerHeight) {
    scrollTo({ top, behavior: 'instant' });
    await pause();
  }
  scrollTo({ top: 0, behavior: 'instant' });
  await pause();
}

// Runs in the page.
function imagesLoaded(limit) {
  return [...document.images].every((image) => image.complete || !image.getClientRects().length
    || image.getBoundingClientRect().top + scrollY >= limit);
}

// Runs in the page.
function measure() {
  const root = document.documentElement;
  return {
    width: root.scrollWidth,
    height: root.scrollHeight,
    overflow: Math.max(0, root.scrollWidth - root.clientWidth),
  };
}

// Runs in the page.
function smallTargets() {
  const selector = 'a[href], button, input:not([type=hidden]), select, textarea, summary, [onclick], '
    + '[role=button], [role=link], [role=checkbox], [role=radio], [role=switch], [role=tab], [role=menuitem]';
  // WCAG 2.5.8 exempts a link in a line of text: inline, with words beside it that are not targets.
  const inLine = (el) => {
    if (!el.matches('a[href], [role=link]') || getComputedStyle(el).display !== 'inline') return false;
    for (let at = el; at.parentElement; at = at.parentElement) {
      const words = [...at.parentElement.childNodes].some((node) => node !== at
        && (node.nodeType === Node.TEXT_NODE || (node.nodeType === Node.ELEMENT_NODE
          && !node.matches(selector) && !node.querySelector(selector) && getComputedStyle(node).display === 'inline'))
        && /[\p{L}\p{N}]/u.test(node.textContent));
      if (words) return true;
      if (getComputedStyle(at.parentElement).display !== 'inline') break;
    }
    return false;
  };
  const large = ({ width, height }) => width >= 24 && height >= 24;
  // A tap on its label ticks a checkbox or radio button, so a large label is a large target.
  const labelled = (el) => el.matches('input[type=checkbox], input[type=radio]')
    && [...el.labels].some((label) => large(label.getBoundingClientRect()));
  return [...document.querySelectorAll(selector)].flatMap((el) => {
    const { width, height } = el.getBoundingClientRect();
    if (!width || !height || large({ width, height }) || labelled(el)) return [];
    if (!el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true }) || inLine(el)) return [];
    const label = (el.getAttribute('aria-label') || el.textContent || el.value || '').trim().slice(0, 40);
    const element = el.tagName.toLowerCase() + (el.id ? `#${el.id}` : '') + (label ? ` "${label}"` : '');
    return [{ element, width: Math.round(width), height: Math.round(height) }];
  });
}

async function picture(browser, page, viewport, scheme, options, path, sheets) {
  const result = {
    target: page.target, url: page.url, status: null, width: viewport.width, scheme,
    file: null, error: null, consoleErrors: [], overflow: 0, cut: false,
  };
  let context;
  const ask = (call) => within(call, options.timeout);
  try {
    // A fresh context per picture: no sign-in and no stored settings.
    context = await browser.newContext({ viewport, colorScheme: scheme, reducedMotion: 'reduce' });
    const tab = await context.newPage();
    tab.on('console', (message) => {
      if (message.type() === 'error') result.consoleErrors.push(message.text());
    });
    tab.on('pageerror', (error) => result.consoleErrors.push(error.message));
    const response = await tab.goto(page.url, { waitUntil: 'load', timeout: options.timeout });
    if (response && /^https?:/.test(response.url())) result.status = response.status();
    await tab.waitForLoadState('networkidle', { timeout: 5000 }).catch(() => {});
    if (scheme === 'dark') await ask(tab.evaluate(setDark, options.dark));
    await ask(tab.evaluate(scrollThrough, MAX_HEIGHT));
    // An image that never arrives is pictured as it is.
    await tab.waitForFunction(imagesLoaded, MAX_HEIGHT, { timeout: 5000 }).catch(() => {});
    await tab.waitForTimeout(options.wait);
    result.url = tab.url();
    const size = await ask(tab.evaluate(measure));
    if (await ask(tab.evaluate(isIconSheet))) sheets.add(page);
    result.overflow = size.overflow;
    result.cut = size.height > MAX_HEIGHT;
    if (viewport.width < 500) result.smallTargets = await ask(tab.evaluate(smallTargets));
    const clip = result.cut ? { x: 0, y: 0, width: size.width, height: MAX_HEIGHT } : undefined;
    await ask(tab.screenshot({ path, fullPage: true, clip, animations: 'disabled', timeout: options.timeout }));
    result.file = basename(path);
  } catch (error) {
    result.error = error.message.split('\n')[0];
  } finally {
    if (context) await ask(context.close()).catch(() => {});
  }
  return result;
}

async function main() {
  const options = readArguments();
  const browser = await launch();
  const pictures = [];
  const sheets = new Set(); // icon sheets fix their own colours, so light and dark are meant to match
  let out;
  // Written at the start and after each page, so an interrupted run leaves its pictures listed.
  const save = () => writeFileSync(join(out, 'report.json'),
    `${JSON.stringify({ tool: TOOL, pictures }, null, 2)}\n`);
  try {
    try {
      out = options.out ? resolve(options.out) : mkdtempSync(join(tmpdir(), 'shoot-'));
      mkdirSync(out, { recursive: true });
      removeLastRun(out);
      save();
    } catch (error) {
      process.stderr.write(`shoot: cannot write to the folder: ${error.message}\n`);
      process.exitCode = 2;
      return;
    }
    console.log(`out: ${out}`);
    for (const [index, page] of options.pages.entries()) {
      const stem = `${String(index + 1).padStart(2, '0')}-${slug(page.url)}`;
      // The pictures of one page are taken side by side, so a dead page costs one load limit.
      const taken = await Promise.all(VIEWPORTS.flatMap((viewport) => SCHEMES.map((scheme) => picture(
        browser, page, viewport, scheme, options, join(out, `${stem}-${viewport.width}-${scheme}.png`), sheets,
      ))));
      for (const light of taken.filter((p) => p.scheme === 'light' && p.file && !sheets.has(page))) {
        const dark = taken.find((p) => p.scheme === 'dark' && p.width === light.width);
        if (dark.file && readFileSync(join(out, light.file)).equals(readFileSync(join(out, dark.file)))) {
          dark.note = SAME;
          console.log(`${SAME}: ${page.target} at ${dark.width} ${HINT}`);
        }
      }
      for (const p of taken) {
        const problem = p.error ?? (p.status >= 400 ? `HTTP ${p.status}` : null);
        if (!problem) continue;
        process.exitCode = 1;
        console.log(`failed: ${page.target} at ${p.width} ${p.scheme}: ${problem}`);
      }
      pictures.push(...taken);
      save();
    }
    console.log(`${pictures.filter((p) => p.file).length} pictures and report.json in ${out}`);
  } finally {
    // A browser that does not close is killed: Playwright does that when the process exits.
    await within(browser.close(), options.timeout).catch(() => process.exit());
  }
}

// Stops at once, as on ^C: Playwright alone would close the browser and let the run go on to report failures.
process.on('SIGTERM', () => process.exit(143));
await main();
