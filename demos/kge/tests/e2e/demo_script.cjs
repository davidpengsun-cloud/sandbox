#!/usr/bin/env node
// The README's Demo script, driven end to end in a browser: each step's commands run as the presenter runs them, each
// click made on the page, and what the step says the audience sees checked there. Playwright for Node, Chromium.
//
// Run it from the demo folder with the API stopped: kge demo-script, Meridian on PORT (8000) and Thornbury beside it on
// PORT2 (8001); PORT2=PORT runs the two one after the other, and HOST2 serves Thornbury on another loopback address;
// Fellmoor, the client onboarded from scratch, is served on PORT3 (8002; a page already serving that port is stopped
// first). With PORTAL_PORT assigned, profiles run sequentially; TEST_PORT serves the candidate preview.
// HEADED=1 shows the browser. It is not part of make test: it builds whatever is missing, serves, compiles, loads,
// releases, rebuilds and restarts the demo, which takes minutes. It starts from a fresh steward queue and the pack as
// committed, and leaves both as it found them: the pack put back, the old hash released again, the decision set aside.
// Each command's output is kept in build/demo-script/; on a failure it stops, names the step and what it saw, and saves
// a screenshot of each page there.
'use strict';

const { spawn, spawnSync } = require('child_process');
const fs = require('fs');
const path = require('path');

const DEMO = path.resolve(__dirname, '..', '..');
const HOST = process.env.HOST || '127.0.0.1';
const PORT = Number(process.env.PORT || 8000);
const PORTAL_PORT = process.env.PORTAL_PORT;
const PORT2 = Number(process.env.PORT2 || (PORTAL_PORT ? PORT : 8001));
const HOST2 = process.env.HOST2 || HOST;
const PORT3 = Number(process.env.PORT3 || (PORTAL_PORT ? PORT : 8002));
const PORT4 = Number(PORTAL_PORT || process.env.PORT4 || 8009);   // the discovery portal, alone, after the steps
const TEST_PORT = Number(process.env.TEST_PORT || 8003);
const PY = process.env.PY || 'python3';
const KGE = path.isAbsolute(PY) ? path.join(path.dirname(PY), process.platform === 'win32' ? 'kge.exe' : 'kge') : 'kge';
const CONTEXT_SERVERS = new Map();
const PAGE_TARGET = new WeakMap();
const FORBIDDEN_REQUESTS = [];
const HEADED = process.env.HEADED === '1';
const SCREENSHOTS = process.env.SCREENSHOTS === '1';
const OUT = path.join(DEMO, 'build', 'demo-script', 'portal');
const SHOTS = path.join(DEMO, 'docs', 'img');
const BUILD_MS = 60 * 60 * 1000;   // a first kge demo builds the estate, the graph and the pipeline: minutes, not an hour
const ANSWER_MS = 120 * 1000;
const SIDE_BY_SIDE = !PORTAL_PORT && (PORT2 !== PORT || HOST2 !== HOST);

let playwright;
try {
  playwright = require('playwright');
} catch (e) {
  console.error('kge demo-script needs Playwright for Node: kge demo-script installs it into build/node');
  process.exit(2);
}

// -- what is run, and what is checked ---------------------------------------------------------------------------------

let checked = 0;
class Failure extends Error {}
function check(ok, what, saw) {
  if (!ok) throw new Failure(saw === undefined ? what : `${what}; saw: ${typeof saw === 'string' ? saw : JSON.stringify(saw)}`);
  checked += 1;
  console.log(`     ok  ${what}`);
}
const say = (s) => console.log(`   ${s}`);
const flat = (s) => String(s || '').replace(/\s+/g, ' ').trim();
// The README's Quick start views (kge demo-script SCREENSHOTS=1): a 1280 x 800 frame of the page as the run reaches each, with what it
// shows scrolled into view and the caret and animations off, so the same data gives the same picture. The run itself
// keeps its own viewport.
async function quickstartShot(page, name, selector) {
  if (!SCREENSHOTS) return;
  fs.mkdirSync(SHOTS, { recursive: true });
  const viewport = page.viewportSize();
  await page.setViewportSize({ width: 1280, height: 800 });
  if (selector) await page.locator(selector).first().scrollIntoViewIfNeeded();
  await page.screenshot({ path: path.join(SHOTS, `quickstart-${name}.png`), animations: 'disabled', caret: 'hide' });
  await page.setViewportSize(viewport);
}

// The kge steps run as a presenter runs them, in a clean environment: no parent runner settings, and Meridian's profile
// unless a step names Thornbury's on its command line, as the README does (whatever .env says). PY and the
// like pass through.
function env(extra) {
  const e = { ...process.env };
  for (const k of ['MAKEFLAGS', 'MFLAGS', 'MAKELEVEL', 'MAKEOVERRIDES']) delete e[k];
  return { ...e, MODEL_PROVIDER: 'none', MODEL_HIGH_PROVIDER: 'none', MODEL_MEDIUM_PROVIDER: 'none', MODEL_LOW_PROVIDER: 'none', PROFILE: 'meridian', SIGNIN: 'passwords', ...extra };
}
let logs = 0;
function logFile(label) {
  fs.mkdirSync(OUT, { recursive: true });
  return path.join(OUT, `${String(++logs).padStart(2, '0')}-${label.replace(/[^a-z0-9]+/gi, '-')}.log`);
}

// A command the presenter types, run to its end: its output is kept in build/demo-script/, and returned.
function run(cmd, args, extra = {}) {
  say(`$ ${cmd === 'sh' ? args[1] : [cmd, ...args].join(' ')}`);
  const r = spawnSync(cmd === 'kge' ? KGE : cmd, args, { cwd: DEMO, env: env(extra), encoding: 'utf8', maxBuffer: 256 * 1024 * 1024 });
  const out = (r.stdout || '') + (r.stderr || '');
  const log = logFile(cmd === 'sh' ? args[1].split(' ')[0] : [cmd, ...args].join(' '));
  fs.writeFileSync(log, out);
  if (r.status !== 0) throw new Failure(`${cmd} ${args.join(' ')} exited ${r.status}: see ${path.relative(DEMO, log)}\n${out.slice(-2000)}`);
  return out;
}
const kge = (...args) => run('kge', args);
// A command the step expects refused: margin exits 1, usage and governance refusals exit 2, and its output is returned for the step to check.
function refused(...args) {
  say(`$ kge ${args.join(' ')}   (refused)`);
  const r = spawnSync(KGE, args, { cwd: DEMO, env: env({}), encoding: 'utf8', maxBuffer: 64 * 1024 * 1024 });
  const out = (r.stdout || '') + (r.stderr || '');
  fs.writeFileSync(logFile(`kge ${args.join(' ')}`), out);
  if (r.status !== (args[0] === 'margin' ? 1 : 2)) throw new Failure(`kge ${args.join(' ')} exited ${r.status}, where the step expects it refused\n${out.slice(-2000)}`);
  return out;
}

async function answers(host, port) {
  try { return (await fetch(`http://${host}:${port}/profile`)).ok; } catch (e) { return false; }
}

// A server the presenter starts (kge demo, kge serve): in a process group of its own, so stopping it (Ctrl-C) stops
// kge, uvicorn and anything else it started. It is up when its page answers.
const SERVERS = new Set();
const CONTEXT_APPS = {
  PORTAL_KNOWLEDGE_HOME: 'off', PORTAL_APP_CONTEXT: 'on', PORTAL_APP_CERTIFY: 'off', PORTAL_APP_DISCOVER: 'off', PORTAL_APP_CEREBRO: 'off',
  PORTAL_CEREBRO_CURATE_WRITES: 'on',
};
async function serve(args, port, host = HOST, extra = {}) {
  const contextApi = ['serve', 'demo'].includes(args[0]) && !args.some((arg) => arg.startsWith('HASH='));
  const profileId = (args.find((arg) => arg.startsWith('PROFILE=')) || 'PROFILE=meridian').slice(8);
  const portalPort = Number(PORTAL_PORT || { meridian: 8090, thornbury: host === HOST ? 8091 : 8101, fellmoor: 8092 }[profileId]);
  if (contextApi && args[0] === 'demo') args = [...args, `KGE_URL=http://${host}:${port}`, `PORTAL_PORT=${portalPort}`];
  if (contextApi) {
    if (args[0] === 'demo') kge('graph', 'pipeline', `PROFILE=${profileId}`);
    kge('passwords', `PROFILE=${profileId}`, 'ROTATE=all');
  }
  if (await answers(host, port)) throw new Failure(`something already answers on ${host}:${port}: stop it, or name another port (PORT, PORT2)`);
  say(`$ kge ${args.join(' ')}`);
  const log = logFile(`kge ${args.join(' ')}`);
  const fd = fs.openSync(log, 'w');
  const proc = spawn(KGE, args, { cwd: DEMO, env: env({ ...(args[0] === 'demo' ? CONTEXT_APPS : {}), ...extra }), detached: true, stdio: ['ignore', fd, fd] });
  fs.closeSync(fd);
  const server = { proc, host, port, log, exited: false };
  proc.on('exit', () => { server.exited = true; });
  SERVERS.add(server);
  const start = Date.now();
  let told = start;
  while (!(await answers(host, port))) {
    if (server.exited) throw new Failure(`kge ${args.join(' ')} stopped before it served: see ${path.relative(DEMO, log)}\n${tail(log)}`);
    if (Date.now() - start > BUILD_MS) throw new Failure(`kge ${args.join(' ')} did not serve within ${BUILD_MS / 60000} minutes`);
    if (Date.now() - told > 60000) { told = Date.now(); say(`  ... still building (${Math.round((told - start) / 60000)} min; ${path.relative(DEMO, log)})`); }
    await sleep(1000);
  }
  if (contextApi) {
    if (args[0] === 'serve') {
      server.portal = await serve(['portal', `PROFILE=${profileId}`, `PORT=${port}`, `KGE_URL=http://${host}:${port}`, `PORTAL_PORT=${portalPort}`], portalPort, HOST, CONTEXT_APPS);
    }
    CONTEXT_SERVERS.set(`${host}:${port}`, { api: `http://${host}:${port}`, portal: `http://${HOST}:${portalPort}`, profile: profileId });
    const deadline = Date.now() + BUILD_MS;
    while (!(await answers(HOST, portalPort))) {
      if (server.exited || Date.now() > deadline) throw new Failure('Context portal did not start');
      await sleep(250);
    }
  }
  return server;
}
async function stop(server) {
  if (server?.portal) await stop(server.portal);
  if (!server || server.exited) { SERVERS.delete(server); return; }
  say(`(Ctrl-C: the API on ${server.host}:${server.port} stopped)`);
  for (const [sig, wait] of [['SIGINT', 30000], ['SIGTERM', 10000], ['SIGKILL', 5000]]) {
    try { process.kill(-server.proc.pid, sig); } catch (e) { /* gone already */ }
    const until = Date.now() + wait;
    while (!server.exited && Date.now() < until) await sleep(200);
    if (server.exited) break;
  }
  while (await answers(server.host, server.port)) await sleep(200);
  SERVERS.delete(server);
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const tail = (file) => { try { return fs.readFileSync(file, 'utf8').slice(-2000); } catch (e) { return ''; } };

// -- the page ---------------------------------------------------------------------------------------------------------

function passwordFor(target, who) {
  const file = path.join(DEMO, profile(target.profile).store, 'run', 'passwords.txt');
  const row = fs.readFileSync(file, 'utf8').split('\n').find((line) => line.trim().split(/\s+/)[0] === who);
  if (!row) throw new Failure(`the private password delivery file has no entry for ${who}`);
  return row.trim().split(/\s+/)[1];
}
async function unjoinCurate(page) {
  const target = PAGE_TARGET.get(page);
  await page.unroute(`${target.portal}/api/config`);
  await page.unroute(`${target.portal}/api/cerebro/steward/**`);
}
async function portalSignIn(page, who, initial = false) {
  const target = PAGE_TARGET.get(page);
  const password = passwordFor(target, who);
  await unjoinCurate(page);
  if (initial) {
    await page.request.delete(`${target.portal}/session`);
    await page.goto(`${target.portal}/context`);
    if (target.profile === 'meridian') await quickstartShot(page, 'sign-in');
    await page.getByLabel('Username', { exact: true }).fill(who);
    await page.getByLabel('Password', { exact: true }).fill(password);
    await page.getByRole('button', { name: 'Sign in', exact: true }).click();
    await page.waitForURL((url) => url.pathname !== '/login');
  } else {
    const response = await page.request.post(`${target.portal}/session`, { data: { username: who, password } });
    check(response.ok(), `shared sign-in as ${who}`, response.status());
    await page.goto(`${target.portal}/context`);
  }
  await page.locator('.context-app').waitFor();
  await page.waitForFunction((person) => document.querySelector('.context-app')?.dataset.person === person, who);
  await contextReady(page);
}
async function contextReady(page) {
  await page.waitForFunction(() => !!document.querySelector('#about-build [data-fact="profile"]')?.textContent.trim());
  await page.locator('#ask-settings').waitFor({ state: 'attached' });
  await page.waitForFunction(() => document.querySelectorAll('#chips button').length > 0);
}
// The Ask bar's answer-settings picker: the arm, the purpose and Rich answers are chosen in its panel, and only a tester
// has those choices.
async function pickerOpen(page) {
  if (!(await page.locator('#ask-settings-panel').isVisible())) await page.locator('#ask-settings').click();
  await page.locator('#ask-settings-panel').waitFor();
}
async function pickerClose(page) {
  if (await page.locator('#ask-settings-panel').isVisible()) await page.locator('#ask-settings').click();
}
async function armChoice(page) {
  await pickerOpen(page);
  const arm = (await page.locator('#ask-settings-arm').count()) ? await page.inputValue('#ask-settings-arm') : null;
  await pickerClose(page);
  return arm;
}
async function pickArm(page, arm) {
  await pickerOpen(page);
  await page.selectOption('#ask-settings-arm', arm);
  await pickerClose(page);
}
async function richChecked(page) {
  await pickerOpen(page);
  const on = await page.isChecked('#rich');
  await pickerClose(page);
  return on;
}
async function setRich(page, on) {
  await pickerOpen(page);
  await page.setChecked('#rich', on);
  await pickerClose(page);
}
async function open(context, port, host = HOST) {
  const page = await context.newPage();
  {
    const target = CONTEXT_SERVERS.get(`${host}:${port}`);
    if (!target) throw new Failure('no portal was started for this Context service');
    PAGE_TARGET.set(page, target);
    await page.route(`${target.api}/**`, (route) => { FORBIDDEN_REQUESTS.push(route.request().url()); route.abort(); });
    const who = { meridian: 'analyst_enterprise.meridian@example.com', thornbury: 'knowledge_engineer.thornbury@example.com', fellmoor: 'knowledge_engineer.fellmoor@example.com' }[target.profile];
    await portalSignIn(page, who, true);
  }
  await contextReady(page);
  return page;
}

// The shared bar and the theme (issue #163): the page drawn in the mode asked for, the bar navy in both, the brand the
// client's name beside its initial with no logo set, and the switcher KGE alone with no PORTAL_URL.
const PAPER = { light: 'rgb(244, 247, 250)', dark: 'rgb(11, 22, 36)' };
const BAR = 'rgb(14, 42, 71)';
async function look(page, mode, theme) {
  {
    const seen = await page.evaluate(() => ({
      paper: getComputedStyle(document.body).backgroundColor,
      bar: getComputedStyle(document.querySelector('header.gb-bar')).backgroundColor,
      context: getComputedStyle(document.querySelector('.context-app')).backgroundColor,
      contextScheme: getComputedStyle(document.querySelector('.context-app')).colorScheme,
      barScheme: getComputedStyle(document.querySelector('header.gb-bar')).colorScheme,
      button: document.querySelector('header.gb-bar button[aria-label^="Theme:"]').getAttribute('aria-label'),
      themeControls: document.querySelectorAll('button[aria-label^="Theme:"]').length,
      scheme: getComputedStyle(document.documentElement).colorScheme,
      chosen: document.documentElement.dataset.theme || 'system',
      banners: document.querySelectorAll('header.v3-topbar, header.gb-bar, [role="banner"]').length,
    }));
    check(seen.paper === PAPER[mode] && seen.bar === BAR && seen.scheme === mode && seen.chosen === theme, 'Context inherits the shared portal theme', seen);
    check(seen.context === (mode === 'light' ? 'rgb(238, 242, 247)' : 'rgb(24, 40, 65)') && seen.contextScheme === mode && seen.barScheme === mode,
      'the rendered Context workspace and bar follow the same theme immediately', seen);
    check(seen.themeControls === 1 && seen.button === `Theme: ${theme[0].toUpperCase()}${theme.slice(1)}`,
      'Context uses the common theme switch', seen);
    check(seen.banners === 1, 'one global bar above Context', seen);
    return;
  }

}

// Picking a principal signs in, in demo mode.
async function signIn(page, who) {
  return portalSignIn(page, who);

}

// The page's workspaces (Ask, Review queue, Onboard, Quality): the one a step uses is selected first, as a person
// would pick its tab.
async function view(page, name) {
  const tab = page.locator(`#nav-${name}`);
  if ((await tab.getAttribute('aria-selected')) !== 'true') await tab.click();
  await page.locator(`#view-${name}`).waitFor({ state: 'visible' });
}
const views = (page) => page.locator('#views [role="tab"]').evaluateAll((ts) => ts.filter((t) => !t.hidden).map((t) => t.dataset.view));
const viewNow = (page) => page.locator('#views [aria-selected="true"]').getAttribute('data-view');
// The examples drop down from the header; a step that uses them opens them. Behind the answer is always shown.
async function unfold(page, id) {
  if (await page.locator(`#${id}`).isHidden()) await page.click(`[aria-controls="${id}"]`);
}

async function waitForOnboard(page, button, scope = '#onboard') {
  await view(page, 'onboard');
  await page.locator('#onboard').waitFor({ state: 'visible' });
  await page.waitForFunction(() => document.querySelector('#onboard').dataset.drawn === document.querySelector('.context-app').dataset.person);
  await page.locator(scope).getByRole('button', { name: button, exact: true }).waitFor({ state: 'visible' });
}

// A button pressed and its POST awaited; returns the job a POST /onboard/run started (its id is what the wait follows),
// or null. Nothing polls GET /onboard while the POST is still in flight.
async function onboardPress(page, button, endpoint, expect, label) {
  const response = page.waitForResponse((r) => r.url().endsWith(endpoint) && r.request().method() === 'POST');
  await button.click();
  const got = await response;
  await got.finished();
  await page.waitForFunction(() => !document.querySelector('#onboard button[aria-busy="true"]'));
  await page.waitForFunction(() => !document.querySelector('#onboard[aria-busy="true"]'));
  if (expect === null ? !got.ok() : got.status() !== expect)
    throw new Failure(`${label} returned ${got.status()}${expect === null ? '' : `, where the step expects ${expect}`}: ${await got.text()}`);
  if (expect !== null) return null;
  const body = await got.json().catch(() => null);
  return body?.job ?? null;
}

async function onboardClick(page, button, endpoint, expect = null, scope = '#onboard') {
  return onboardPress(page, page.locator(scope).getByRole('button', { name: button, exact: true }), endpoint, expect, button);
}

// The job a press started, followed by its id to its end within the build's deadline: an earlier job of the same step,
// still the last one on record, is never taken for it.
async function waitForOnboardJob(page, started, step, state) {
  if (!started?.id || started.step !== step)
    throw new Failure(`${step} started no job: ${JSON.stringify(started)}`);
  const deadline = Date.now() + BUILD_MS;
  let job;
  while (Date.now() < deadline) {
    job = await page.evaluate(async () => (await (await fetch(document.querySelector('.context-app') ? '/api/context/onboard' : '/onboard')).json()).job);
    if (job?.id === started.id && job.state !== 'running') break;
    await sleep(500);
  }
  if (job?.id !== started.id || job.state === 'running')
    throw new Failure(`timed out waiting for ${step} (${started.id}): ${JSON.stringify(job)}`);
  if (job.state !== state)
    throw new Failure(`${step} ended ${job.state}, wanted ${state}: ${job.message || job.log_tail || ''}`);
  await page.waitForFunction(({ id, state }) => {
    const job = document.querySelector('#ob-job');
    return job?.dataset.jobId === id && job.dataset.state === state && !document.querySelector('#onboard[aria-busy="true"]');
  }, { id: started.id, state }, { timeout: BUILD_MS });
}

// A question asked, by a click on its sample question (from the whole list if it is not among the first), by a press the
// caller makes (a clarification's choice), or typed into the box; returns what its card shows, once the panel beside it
// describes it. It waits for Ask to be done, not for the Trace tab to change: a compact answer, anyone's but an
// engineer's, carries no trace, so two in a row leave the tab as it was.
async function ask(page, question, { sample = false, press = null } = {}) {
  await view(page, 'ask');
  const before = await page.locator('#thread .exchange').count();
  if (sample) {
    await unfold(page, 'examples');
    const chip = () => page.locator(`#chips button[data-q="${question.replace(/["\\]/g, '\\$&')}"]`);
    if (!(await chip().count())) await page.click('#chips button.more');
    if ((await chip().count()) !== 1) throw new Failure(`"${question}" is not a sample question on the page`);
    await chip().click();
  } else if (press) {
    await press();
  } else {
    await page.fill('#q', question);
    await page.click('#ask');
  }
  await page.waitForFunction((n) => document.querySelectorAll('#thread .exchange').length > n, before);
  const card = page.locator('#thread .exchange').first().locator('.msg:not(.q):not(.skeleton)');
  await card.waitFor({ timeout: ANSWER_MS });
  await page.waitForFunction(() => {
    const button = document.querySelector('#ask'), first = document.querySelector('#thread .exchange');
    return button && !button.disabled && button.textContent === 'Ask' && first && !first.matches('[aria-busy="true"]')
      && !first.querySelector('.skeleton, [aria-busy="true"]') && !document.querySelector('#tab-trace .stage-running');
  }, null, { timeout: ANSWER_MS });
  // What the card shows, its source details opened; what it did, by its code, and the plain words its badge says: the
  // answer's mode (Certified, AI-Generated) where it has one, with its code in the badge's title, else what happened.
  await card.evaluate((c) => c.querySelectorAll('details').forEach((d) => { d.open = true; }));
  const text = flat(await card.innerText());
  const behaviour = (await card.getAttribute('data-behaviour')) || '';
  const badge = card.locator('.badge').first();
  const label = flat(await badge.textContent());
  const mode = await badge.getAttribute('data-answer-mode');
  const code = (await badge.getAttribute('title')) || '';
  const fig = (await card.locator('.fig').count()) ? flat(await card.locator('.fig').first().innerText()) : null;
  // The reason the card gives, its first line of small print, without the badge that labels it.
  const reason = flat(await card.evaluate((c) => {
    const small = c.querySelector('.small');
    if (!small) return '';
    const copy = small.cloneNode(true);
    copy.querySelectorAll('.badge').forEach((b) => b.remove());
    return copy.textContent;
  }));
  const parts = await card.locator('table.parts tr').evaluateAll((rows) => rows.slice(1).map((r) => [...r.cells].map((c) => c.textContent.trim())));
  return { text, behaviour, label, mode, code, fig, parts, reason, question };
}

async function tab(page, name) {
  await unfold(page, 'detail');
  await view(page, 'ask');
  await page.click(`.tabs button[data-tab="${name}"]`);
  try {
    await page.waitForFunction((name) => {
      const panel = document.querySelector(`#tab-${name}`);
      return panel && !panel.hidden && !panel.textContent.includes('Loading the resolved map…');
    }, name, { timeout: 20000 });
  } catch (error) {
    throw new Failure(`Behind-the-answer tab "${name}" did not finish loading: ${error.message}`);
  }
  await page.locator(`#tab-${name}`).evaluate((t) => t.querySelectorAll('details').forEach((d) => { d.open = true; }));   // what folds away, opened
  return flat(await page.locator(`#tab-${name}`).innerText());
}
async function runTrace(page) {
  await unfold(page, 'detail');
  await view(page, 'ask');
  await page.click('.tabs button[data-tab="trace"]');
  return JSON.parse(await page.locator('#tab-trace details pre').textContent()).run_trace;   // the raw JSON, behind its toggle
}
// About this release, behind the ⓘ at the end of the tab bar: its labelled rows' facts (release, as_of, client, profile,
// artifact), read whether or not the popover is open. headerChanged waits until any of them differs from `before`.
const facts = () => JSON.stringify(Object.fromEntries([...document.querySelectorAll('#about-build [data-fact]')].map((f) => [f.dataset.fact, f.textContent.trim()])));
const header = async (page) => JSON.parse(await page.evaluate(facts));
const headerChanged = (page, before) => page.waitForFunction(`(${facts})() !== ${JSON.stringify(JSON.stringify(before))}`);

function figure(a, value, what) {
  check(a.fig === value, `${what || `"${a.question}"`}: ${value}`, a.fig === null ? `${a.behaviour}: ${a.text}` : a.fig);
}
async function noFigure(a, what) {
  check(!a.fig && !a.parts.some((p) => /\d/.test(p[1] || '')), `${what || `"${a.question}"`}: no figure (${a.behaviour})`, a.text);
}

// -- the profile's paths, as make reads them --------------------------------------------------------------------------

function profile(id) {
  const r = spawnSync(PY, ['-m', 'kge.pipeline.profile', '--make', '--profile', id], { cwd: DEMO, env: env({}), encoding: 'utf8' });
  if (r.status !== 0) throw new Failure(`${PY} -m kge.pipeline.profile --profile ${id}: ${r.stderr || r.stdout}`);
  return Object.fromEntries(r.stdout.trim().split(/\s+/).map((kv) => kv.split(/=(.*)/s).slice(0, 2)));
}

// -- the steps --------------------------------------------------------------------------------------------------------

// Context is the knowledge engineers' tool, and business users ask in Cerebro (#466): every step that asks in Context
// and reads what lies behind an answer, its Plan, SQL or Trace, asks as the profile's knowledge engineer, since anyone
// else's answer is compact (the role matrix's row 7). The analysts are kept for what only they show: what an end user is
// offered, a reader of one unit refused, another person dropping the conversation.
const ENGINEER = 'knowledge_engineer.meridian@example.com';
const PACK = path.join(DEMO, 'clients', 'meridian', 'pack.yaml');
const ALIAS_AT = '    - {phrase: revenue, term: revenue}\n';
const ALIAS = '    - {phrase: takings, term: revenue}\n';
const TAKINGS = 'Total retail takings for June 2025';
const DES = 'What was the Digital Engagement Score for June 2025?';
const XB3 = 'NNA in FY26-Q1 from clients who also bank with Retail';
const MASKED = String.raw`grep -rhoE '[a-z.*]+@example\.com' build/landing/meridian/current/documents | sort -u`;
// The Wealth samples graph on does not answer as the set expects (the README names each, and what the page gives).
const NO_FIGURE = {
  W11: 'How many accounts did household 5001 hold at 31 Dec 2024?',
  XB4: "Of FY26-Q1 advisory inflows, how much came from the client's own retail accounts?",
  XB5: 'Retail customers with average balance above $8,000 in June 2025: how many are covered by a wealth advisor, by advisor office?',
  XB1: 'How many clients hold both retail deposits and advisory AUM at 31 Mar 2025?',
  W06: 'NNA from BROKERAGE in FY26-Q1',
  W18: 'Sum of NNA_ELIG_FLG flows by SRC_SYS_CD in FY26-Q1',
};
const APPROVED_ABSTENTION = 'For dual clients, deposits vs AUM and AUM share of total, 31 Mar 2025';

const state = { browser: null, context: null, context2: null, context3: null, meridian: null, thornbury: null, fellmoor: null, page: null, pack: null,
  released: null, oldHash: null, decided: false, onboarding: null, newClient: false };

async function buildAndServe() {
  const before = profile('meridian');
  const journal = path.join(DEMO, before.store, 'overlay', 'decisions.jsonl');
  check(!fs.existsSync(journal) || fs.readFileSync(journal, 'utf8').trim() === '',
    'a fresh steward queue to start from (else: kge reset-overlay graph pipeline, with the API stopped)', journal);
  check(!fs.readFileSync(PACK, 'utf8').includes(ALIAS), 'the pack as committed: no takings alias in it');
  state.meridian = await serve(['demo', 'DEMO_MODE=1', `PORT=${PORT}`], PORT);
  const p = profile('meridian');
  const release = path.basename(fs.realpathSync(path.join(DEMO, p.landed)));
  const manifest = JSON.parse(fs.readFileSync(path.join(DEMO, p.landed, 'manifest.json'), 'utf8'));
  state.page = await open(state.context, PORT);
  await portalContracts(state.page);
  await releaseMessages(state.page);
  await qualityShapes(state.page);
  await look(state.page, 'light', 'system');

  const h = await header(state.page);
  check(h.profile === 'meridian' && h.client === 'meridian', 'the header names the profile, meridian', h);
  check(h.release === release && h.as_of === manifest.as_of, `the header names the landed release, ${release}, as of ${manifest.as_of}`, h);
  check(h.artifact === p.current.slice(0, 12), 'the header names the artifact current points at', h);
  state.oldHash = p.current;
  // What landed of the documents' e-mail addresses, beside what the raw documents hold (the landing zone's own step).
  const landed = run('sh', ['-c', MASKED]).trim().split('\n');
  const raw = run('sh', ['-c', String.raw`grep -rhoE '[a-z.]+@example\.com' build/docs | sort -u`]).trim().split('\n');
  check(landed.filter((a) => !a.includes('*')).join() === 'records@example.com', 'the role mailbox, and nothing else, landed in clear: records@example.com', landed);
  const personal = raw.filter((a) => a !== 'records@example.com');
  const redact = (a) => a[0] + '*'.repeat(a.indexOf('@') - 1) + a.slice(a.indexOf('@'));
  check(personal.length > 0 && personal.every((a) => landed.includes(redact(a))),
    `each customer's address in the raw documents (${personal.length}) landed masked, as m********@example.com and the like`, { raw, landed });
}

async function developerLanding(page, target) {
  const context = await page.context().browser().newContext({ storageState: await page.context().storageState() });
  try {
    const reference = await context.newPage();
    await reference.setViewportSize({ width: 320, height: 800 });
    await reference.addInitScript(() => Object.defineProperty(navigator, 'clipboard', { value: { writeText: async value => { window.copiedText = value; } } }));
    await reference.goto(target.api + '/');
    await reference.getByRole('heading', { name: 'Build on Context', exact: true }).waitFor();
    check(await reference.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'the developer landing page fits a phone');
    await reference.getByRole('button', { name: 'Copy the API address', exact: true }).click();
    check(await reference.evaluate(() => window.copiedText === document.querySelector('#api-address').textContent), 'API Copy copies this installation address');
    await reference.getByRole('button', { name: 'Copy the client config', exact: true }).click();
    check(await reference.evaluate(() => JSON.parse(window.copiedText).mcpServers.context.headers.Authorization === 'Bearer <access_token>'), 'config Copy copies valid JSON with the bearer header');
  } finally {
    await context.close();
  }
}

async function portalContracts(page) {

  const target = PAGE_TARGET.get(page);
  // Fixture bearer tokens stay in memory, never in the logs or the browser.
  const made = spawnSync(KGE, ['tokens', `PROFILE=${target.profile}`], { cwd: DEMO, env: env({}), encoding: 'utf8' });
  if (made.status !== 0) throw new Failure('could not prepare fixture identity tokens');
  const personas = [...made.stdout.matchAll(/^(\S+@\S+)\s+(\S+)$/gm)].map((match) => ({ who: match[1], token: match[2] }));
  check(personas.length >= 5, 'the role contract check includes every installed fixture identity');
  const cases = [
    ['/onboard', 'GET'], ['/steward/queue', 'GET'], ['/versions', 'GET'], ['/golden', 'GET'],
    ['/map/revenue', 'GET'], ['/ask', 'POST', { question: 'Total retail revenue for June 2025', arm: 'graph' }],
    ['/onboarding-guide?role=operator', 'GET'], ['/onboard/run', 'POST', { step: 'invalid-step' }],
    ['/sql/check', 'POST', { query: 'DROP TABLE secret' }],
  ];
  for (const { who: persona, token } of personas) {
    for (const [route, method, body] of cases) {
      const options = { method, headers: { authorization: `Bearer ${token}`, ...(body ? { 'content-type': 'application/json' } : {}) }, ...(body ? { body: JSON.stringify(body) } : {}) };
      const direct = await fetch(target.api + route, options);
      const bff = await fetch(target.portal + '/api/context' + route, options);
      check(direct.status === bff.status, `${persona}: BFF status matches the service for ${route}`, [direct.status, bff.status]);
      if (!direct.ok) check(await direct.text() === await bff.text(), `${persona}: BFF keeps the exact refusal message for ${route}`);
    }
  }
  await portalSignIn(page, 'analyst_enterprise.meridian@example.com');
  check(await page.locator('#nav-tools, #view-tools, #sql-check').count() === 0, 'Context has no Tools tab or SQL check controls');
  const reference = await page.request.get(target.portal + '/api/context/docs');
  check(reference.ok() && (await reference.text()).includes('/api/context/openapi.json'), 'developer reference comes from the BFF');
  const schema = await (await page.request.get(target.portal + '/api/context/openapi.json')).json();
  check(schema.servers[0].url === '/api/context', 'interactive reference calls the BFF too');
  const standalone = await fetch(target.api + '/');
  check(standalone.status === 200 && (await standalone.text()).includes('Build on Context'), 'the developer landing page is available during the portal walkthrough');
  await developerLanding(page, target);
  const openedDocs = page.waitForEvent('popup');
  await page.locator('header.gb-bar').getByRole('link', { name: 'Context docs (opens in a new tab)' }).click();
  const ownDocs = await openedDocs;
  await ownDocs.getByRole('heading', { name: 'Docs', exact: true }).waitFor();
  check(ownDocs.url().startsWith(target.portal + '/api/context/onboarding-guide'), 'the global bar opens Context’s own Docs through the portal');
  check(await ownDocs.getByRole('link', { name: 'Knowledge docs', exact: true }).count() === 1, 'Context Docs links to the Knowledge docs');
  await ownDocs.close();
  await view(page, 'docs');
  await page.frameLocator('#role-docs').getByRole('heading').first().waitFor();
  const docs = page.frameLocator('#role-docs');
  check(!/\bKGE\b/.test(await docs.locator('body').innerText()), 'the guide uses the product name');
  await docs.getByRole('link', { name: 'Developers and agent builders', exact: true }).click();
  await docs.locator('#connection-api').waitFor();
  const apiAddress = await docs.locator('#connection-api').innerText();
  const mcpAddress = await docs.locator('#connection-mcp').innerText();
  const config = JSON.parse(await docs.locator('#connection-config').innerText());
  check(apiAddress === target.api && mcpAddress === target.api + '/mcp' && config.mcpServers.context.url === mcpAddress,
    'developer docs show the actual API and MCP addresses and matching connection settings');
  const username = 'analyst_enterprise.meridian@example.com';
  const exchange = await page.request.post(apiAddress + '/session/token', { data: { username, password: passwordFor(target, username) } });
  check(exchange.ok(), 'the developer follows the documented sign-in token exchange');
  const issued = await exchange.json();
  check(issued.token_type.toLowerCase() === 'bearer' && issued.expires_in === 900 && !!issued.access_token,
    'the exchange returns the documented short-lived personal bearer token');
  const mcp = await page.request.post(mcpAddress, { headers: { Authorization: `Bearer ${issued.access_token}`, Accept: 'application/json, text/event-stream' },
    data: { jsonrpc: '2.0', id: 1, method: 'tools/list', params: {} } });
  check(mcp.ok() && (await mcp.json()).result.tools.some((tool) => tool.name === 'get_context'),
    'the documented MCP connection accepts the exchanged personal token');
  await view(page, 'ask');
}

async function releaseMessages(page) {
  const mode = await (await page.request.get(new URL('/api/context/mode', page.url()).href)).json();
  check(mode.released === true && mode.message === null, 'the serving page reports a release', mode);
  const message = 'nothing released for <img src=x onerror=alert(1)>: release first';
  await page.route('**/mode', route => route.fulfill({json: {...mode, released:false, message}}));
  // Context gets mode in its opening response.
  const emptyRelease = async route => {
    const response = await route.fetch();
    const body = await response.json();
    await route.fulfill({ response, json: { ...body, mode: { ...body.mode, released: false, message } } });
  };
  await page.route('**/api/context/bootstrap', emptyRelease);
  await page.reload();
  await contextReady(page);
  const banner = page.locator('#release-banner');
  check(await banner.isVisible() && await banner.textContent() === message && await banner.locator('img').count() === 0,
    'an empty release is a visible, escaped banner');
  await page.unroute('**/mode');
  await page.unroute('**/api/context/bootstrap', emptyRelease);
  await page.reload();
  await contextReady(page);
  check(await banner.isHidden(), 'the release banner clears when a release is served');
  let record = {
    lock:{changes:[]}, inputs:{ignored:['clients/c/<img src=x>'], suggestion:'inputs:\n  catalogue: <script>bad()</script>',
      upload:{sha256:'a'.repeat(64)}}, people:{reloaded:true,added:['<img src=x>'],removed:['old']}, rechecked:true,
  };
  const candidateChanges = async route => {
    const response = await route.fetch();
    const body = await response.json();
    await route.fulfill({ response, json: { ...body, changes: record, change_lines: null } });
  };
  await page.route('**/onboard', candidateChanges);
  await signIn(page, 'steward_glossary.meridian@example.com');
  await view(page, 'onboard');
  const changes = page.locator('#ob-changes');
  await changes.filter({ hasText: 'Ignored: clients/c/<img src=x>' }).waitFor();
  const text = await changes.textContent();
  check(text.includes('Ignored: clients/c/<img src=x>') && text.includes('Upload aaaaaaaaaaaa') &&
    !text.includes('People reloaded:') && text.includes('Checked again: the last check did not pass') &&
    await changes.locator('img,script').count() === 0, 'the steward sees escaped input changes', text);
  check((await changes.locator('pre').textContent()).includes('\n  catalogue: <script>'),
    'the declarations keep their indentation');
  record = null;
  await page.reload();
  await contextReady(page);
  await view(page, 'onboard');
  await page.waitForFunction(() => document.querySelector('#onboard').dataset.drawn && !document.querySelector('#onboard[aria-busy="true"]'));
  check(await changes.textContent() === '', 'candidate changes clear when no change record is returned');
  await page.unroute('**/onboard', candidateChanges);
  await signIn(page, 'analyst_enterprise.meridian@example.com');
}

async function qualityShapes(page) {
  const endpoint = PAGE_TARGET.get(page).portal + '/api/context/shapes';
  const [response] = await Promise.all([
    page.waitForResponse((r) => r.url() === endpoint && r.request().method() === 'GET'),
    signIn(page, ENGINEER).then(() => view(page, 'quality')),
  ]);
  check(response.ok(), 'Quality reads the served question shapes through the portal', response.status());
  const { groups } = await response.json();
  const expectedHeadings = ['Golden set results', 'The A/B harness', 'Release gate', 'Baselines', 'Question shapes'];
  const headings = await page.locator('#control > section.panel > h2').allTextContents();
  check(JSON.stringify(headings) === JSON.stringify(expectedHeadings),
    'Quality shows Question shapes after Golden set results, The A/B harness, Release gate and Baselines', headings);
  const panel = page.locator('#shapes');
  const empty = panel.getByText('No question shapes are declared in this release.', { exact: true });
  const table = panel.getByRole('table');
  const error = panel.getByRole('alert');
  await empty.or(table).or(error).first().waitFor();
  check(await error.count() === 0 && !/\[object Object\]|\bNaN\b|\bundefined\b/.test(await panel.innerText()),
    'Question shapes renders readable evidence without a load error');
  if (groups.length === 0) {
    check(await empty.isVisible() && await table.count() === 0, 'Question shapes explains that this release declares none');
  } else {
    const expected = groups.map(group => group.shapes.map(shape => shape.id));
    const shown = await table.locator('tbody').evaluateAll(bodies => bodies.map(body =>
      [...body.querySelectorAll('th[scope="row"] code')].map(code => code.textContent.trim())));
    check(!(await empty.isVisible()) && JSON.stringify(shown) === JSON.stringify(expected),
      'Question shapes shows one row per declared shape in its coupled group',
      { expected: expected.map(rows => rows.length), shown: shown.map(rows => rows.length) });
  }
  const viewport = page.viewportSize();
  try {
    await page.setViewportSize({ ...viewport, width: 390 });
    check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
      'Quality fits a 390px viewport without sideways page scroll');
  } finally {
    await page.setViewportSize(viewport);
  }
  await signIn(page, 'analyst_enterprise.meridian@example.com');
  check(!(await views(page)).includes('quality'), 'Quality stays out of the analyst’s workspaces');
}

async function wealthQuestions() {
  const page = state.page;
  {
    await page.getByRole('button', { name: /^Account:/ }).click();
    await page.getByRole('button', { name: 'Sign out', exact: true }).click();
    await page.getByRole('heading', { name: 'Sign in', exact: true }).waitFor();
    await page.goto(PAGE_TARGET.get(page).portal + '/context');
    await page.getByRole('heading', { name: 'Sign in', exact: true }).waitFor();
    check(await page.locator('.context-app, #ask').count() === 0, 'signed out, Context requires the shared sign-in before showing its workspaces');
    const refused = await page.request.get(PAGE_TARGET.get(page).portal + '/api/context/bootstrap');
    check(refused.status() === 401, 'signed out, the Context opening call is refused');
    await signIn(page, ENGINEER);
  }
  await view(page, 'ask');
  await unfold(page, 'examples');
  const sets = await page.locator('#chips .set').evaluateAll((ss) => ss.map((s) => [s.dataset.set, s.textContent]));
  check(sets.some(([s]) => /^golden v\d/.test(s)) && sets.some(([s]) => /^golden_wealth v6/.test(s)), 'the sample questions are the golden set\'s and golden_wealth_v1\'s (v6 since #709)', sets);
  check(sets.every(([, shown]) => !/_|\bv\d/.test(shown)) && sets.some(([, shown]) => shown === 'Wealth questions'),
    'each set is named in plain words (Wealth questions), its id and version kept for a tooltip', sets);
  const first = await page.locator('#chips button[data-q]').evaluateAll((bs) => bs.map((b) => b.dataset.q));
  const misses = Object.values(NO_FIGURE).filter((q) => first.includes(q));
  check(misses.length === 0, 'none of the first few is one graph on does not answer as the set expects', misses);
  const more = page.locator('#chips button.more');
  check(flat(await more.innerText()) === 'All 193 sample questions', 'All 193 sample questions shows the rest (#474: golden 45, golden_wealth 26, SAGE 117, figures 4, documents 1)', await more.innerText());
  await more.click();
  check(await page.locator('#chips button[data-q]').count() === 193, 'all 193 shown', await page.locator('#chips button[data-q]').count());
  // Those graph on does not answer as the set expects are marked known misses, from the profile's A/B baseline.
  const known = Object.values(NO_FIGURE);
  const marked = await page.locator('#chips button.miss').evaluateAll((bs) => bs.map((b) => [b.dataset.q, b.querySelector('.tag')?.textContent]));
  check(marked.length === known.length && known.every((q) => marked.some(([m, tag]) => m === q && tag === 'known miss')),
    `each of the ${known.length} graph on does not answer as the set expects, and no other, is marked known miss`, marked);
  const note = flat(await page.locator('#chips .note').innerText());
  const noteTip = await page.locator('#chips .note').getAttribute('title');
  check(/^Known miss: the graph arm does not answer it as the set expects/.test(note) && (noteTip.includes("release baseline")),
    'a note and its tooltip explain the known misses', { note, noteTip });
  await signIn(page, 'analyst_enterprise.meridian@example.com');
  check(await armChoice(page) === null, 'an end user is offered no arm: they ask on the default');
  // An analyst lands on Ask, and sees no steward queue and no onboarding: only what the role can use.
  check(JSON.stringify(await views(page)) === ('["ask","docs"]') && (await viewNow(page)) === 'ask',
    'an analyst sees their query workspaces and lands on Ask', await views(page));
  await pickerOpen(page);
  check(!(await page.locator('#ask-settings-panel').locator('#purpose, #rich').count()) && !(await page.locator('#settings').count()),
    'the tester settings, Purpose and Rich answers, are hidden from an end user: the picker holds neither');
  await pickerClose(page);
  // Context is the knowledge engineers' tool; business users ask in Cerebro (its part of the walkthrough). What lies
  // behind an answer (its Plan, SQL and Trace) is the engineer's, so the questions are asked as the engineer.
  await signIn(page, ENGINEER);
  await view(page, 'ask');
  await pickerOpen(page);
  check(await page.inputValue('#ask-settings-panel #purpose') === 'analysis' && !(await page.isChecked('#ask-settings-panel #rich')),
    'a tester finds Purpose and Rich answers in the picker, for analysis and off', await page.inputValue('#purpose'));
  await pickerClose(page);
  await pickArm(page, 'graph');
  // While a question is on its way, Ask is busy and a placeholder answer stands in, marked busy.
  await page.fill('#q', 'NNA for March 2025 as reported');
  const busy = await page.evaluate(() => {
    document.querySelector('#ask').click();
    const b = document.querySelector('#ask');
    return { disabled: b.disabled, text: b.textContent, skeleton: !!document.querySelector('#thread .exchange .skeleton[aria-busy="true"]') };
  });
  check(busy.disabled && busy.text === 'Asking…' && busy.skeleton, 'while it asks, Ask is disabled and says Asking…, and a busy placeholder stands in for the answer', busy);
  await page.locator('#thread .exchange').first().locator('.msg[data-behaviour]').waitFor({ timeout: ANSWER_MS });
  await page.waitForFunction(() => document.querySelector('#tab-trace').innerHTML.includes('What ran'), null, { timeout: ANSWER_MS });
  check(await page.locator('#ask').evaluate((b) => !b.disabled && b.textContent === 'Ask' && !document.querySelector('.skeleton')), 'and once answered, Ask is back');
  const reported = await ask(page, 'NNA for March 2025 as reported', { sample: true });
  await portalProcessLayout(page);
  const folded = flat(await page.locator('#chips button.more').textContent());   // the examples fold away once asked
  check(folded === 'All 193 sample questions' && (await page.locator('#examples').isHidden()), 'picking one folds the list back, and the examples away', folded);
  await page.waitForFunction(() => {
    const r = document.querySelector('#thread .exchange').getBoundingClientRect();
    return r.top >= 0 && r.top < window.innerHeight;
  });
  check(true, 'and the page scrolls to the question and its answer');
  figure(reported, '5,929,714.83');
  check(/Certified NNA/.test(reported.text), 'answered as reported, which is Certified NNA', reported.text);
  check(reported.label === 'Certified' && reported.mode === 'certified' && reported.code === 'figure' && reported.behaviour === 'figure',
    'its badge says Certified, its answer mode in plain words, its code (figure) kept for a tooltip', reported);
  const shown = page.locator('#thread .exchange').first();
  const labelled = { label: flat(await shown.locator('.figlabel').innerText()), currency: flat(await shown.locator('[data-currency]').textContent()) };
  check(labelled.label === 'Certified NNA · March 2025 · current' && labelled.currency === 'USD',
    'the figure is labelled with its metric, period and basis, Certified NNA · March 2025 · current, and its currency, USD', labelled);
  const badges = await page.locator('#thread .badge').allTextContents();
  check(badges.every((b) => !/_/.test(b)), 'no badge on the thread shows a code', badges);
  // The tabs behind the answer are ARIA tabs: arrow keys move between them, one tab stop.
  await unfold(page, 'detail');
  await page.focus('#detail .tabs [data-tab="map"]');
  await page.keyboard.press('ArrowRight');
  const moved = await page.evaluate(() => ({ focus: document.activeElement.dataset.tab, selected: document.querySelector('#detail [aria-selected="true"]').dataset.tab,
    stops: [...document.querySelectorAll('#detail [role="tab"]')].filter((t) => t.tabIndex === 0).length, shown: !document.querySelector('#tab-plan').hidden }));
  check(moved.focus === 'plan' && moved.selected === 'plan' && moved.stops === 1 && moved.shown, 'ArrowRight moves from Map to Plan and shows it; one tab stop', moved);
  await page.keyboard.press('End');
  check(await page.evaluate(() => document.activeElement.getAttribute('aria-selected') === 'true' && document.activeElement.dataset.tab === 'trace'), 'End moves to Trace');
  await page.keyboard.press('Home');
  check(await page.evaluate(() => document.activeElement.dataset.tab === 'sources' && !document.querySelector('#tab-sources').hidden), 'Home moves to Sources');
  await quickstartShot(page, 'ask', '#thread .exchange');
  const timeline = await page.locator('#tab-trace table tr').evaluateAll((rows) => rows.map((r) => r.cells[1]?.textContent.trim()));
  check(timeline[0] === 'What ran' && ['access', 'gate', 'execute'].every((s) => timeline.includes(s)),
    'the Trace tab is a timeline of the stages that ran, the raw JSON behind a toggle', timeline);
  check(await page.locator('#nav-tools, #view-tools, #sql-check').count() === 0, 'the SQL check is available only through the API');
  const sqlCheck = async (query) => {
    const response = await page.request.post(new URL('/api/context/sql/check', page.url()).href, { data: { query } });
    check(response.ok(), 'the SQL check API answers for the signed-in knowledge engineer');
    return response.json();
  };
  const allowed = await sqlCheck('SELECT count(*) FROM monthly_revenue');
  check(allowed.ok, 'the SQL check API allows a read of a table the engineer may read, without running it', allowed);
  const email = await sqlCheck('SELECT email FROM customer');
  check(!email.ok && email.reasons.some((reason) => reason.includes('restricted personal data')), 'and refuses a restricted column', email);
  const unknown = await sqlCheck('SELECT count(*) FROM no_such_table');
  check(!unknown.ok && unknown.reasons.some((reason) => reason.includes('not available: no_such_table')), 'and says a table it does not know is not available, as one it may not read is', unknown);
  const restated = await ask(page, 'NNA for March 2025 restated', { sample: true });
  figure(restated, '9,479,714.83');
  const restatedSql = await tab(page, 'plan');
  const latest = await ask(page, 'NNA for the latest month', { sample: true });
  figure(latest, '6,647,562.78');
  check(/June 2025/.test(latest.text), 'the latest month released: June 2025', latest.text);
  const exchanges = page.locator('#thread .exchange');
  const latestSql = await tab(page, 'plan');
  const heading = () => page.locator('#detail h2').textContent();   // the heading as written: the page shows it in capitals
  const current = () => exchanges.evaluateAll((xs) => xs.map((x) => x.getAttribute('aria-current')));
  await exchanges.nth(1).click();
  const selected = await current();
  check(selected[1] === 'true' && selected.filter((m) => m === 'true').length === 1, 'the earlier exchange is the one marked current', selected);
  check((await heading()).includes('NNA for March 2025 restated') && (await tab(page, 'plan')) === restatedSql,
    'an earlier exchange restores its question and answer details', await page.locator('#detail').innerText());
  await exchanges.first().focus();
  await page.keyboard.press('Enter');
  check((await current())[0] === 'true', 'Enter on the latest exchange marks it current', await current());
  check((await heading()).includes('NNA for the latest month') && (await tab(page, 'plan')) === latestSql,
    'the latest exchange restores its question and answer details', await page.locator('#detail').innerText());
  const july = await ask(page, 'NNA for July 2025', { sample: true });
  await noFigure(july);
  check(/not released yet/.test(july.text) && july.text.includes('The latest released month is June 2025'), 'July 2025 is not released yet; the latest released month is June 2025', july.text);
  const nna = await ask(page, 'What is NNA?');
  check(nna.behaviour === 'cite_certified' && nna.label === 'Definition' && nna.code === 'cite_certified'
    && nna.text.includes('Money clients bring to the firm'),
    '"What is NNA?": net new assets as the certified definition gives it, its badge Definition, its code (cite_certified) kept for a tooltip', { label: nna.label, mode: nna.mode, code: nna.code, text: nna.text });
  check(nna.text.includes('Cited:') && nna.text.includes('MD-NET-NEW-ASSETS') && !nna.text.includes('Cites:'), 'the certified NNA definition is cited, once', nna.text);
  const listed = await tab(page, 'sources');
  const sects = await page.locator('#tab-sources .sect').allTextContents();
  check(sects.join(' | ') === 'Cited | Shown, not used' && listed.includes('MD-NET-NEW-ASSETS'),
    'the Sources tab names the certified NNA definition', sects.join(' | ') + ': ' + listed);
  for (const [id, q] of Object.entries(NO_FIGURE)) {
    const a = await ask(page, q, { sample: true });
    await noFigure(a, `${id}, "${q}"`);
    check(a.reason.length > 20, `${id} says why: ${a.reason}`, a.text);
    if (await page.locator('#conversation').isVisible()) await page.click('[data-testid="rail-new-conversation"]');
  }
  const excluded = await ask(page, 'How many accounts were excluded from NNA at 31 Mar 2025?');
  check(excluded.behaviour === 'abstain' && /no condition on/.test(excluded.reason), 'W08 says the declared NNA context applies no exclusion condition', excluded.text);
  await noFigure(excluded, 'W08: the retired exclusion population');
  const dual = await ask(page, APPROVED_ABSTENTION, { sample: true });
  check(dual.behaviour === 'abstain', 'XB2 abstains on the undeclared dual-client share', dual.text);
  await noFigure(dual);
  await plannerConversation();
}

// The Ask page's conversation on the live API (#316), with what ask_planner.cjs drives on stubbed answers: the page's
// requests to /ask and /answer are watched, never answered for it, so each check is on what the rules path returns. A
// follow-up sends the history the last answer returned; an abstention returns none and ends the conversation; the
// purpose, the arm or the person changing drops it; a clarification's choice resends the question with the chosen label
// and its history, and is answered.
const G023 = 'How many customers does the bank have across Retail and Corporate?';
const NNA_JUNE = 'NNA for June 2025';
const NNA_APRIL = 'And for April 2025?';
async function takeAskBody(page, at, question) {
  const handle = await page.waitForFunction(({ at, question }) => {
    const list = window.__askBodies || [];
    for (let i = list.length - 1; i >= 0; i--) {
      const item = list[i];
      if (item.run) continue;   // a polled background run, taken below by its id
      if (at && !new URL(item.url, location.href).pathname.endsWith(at)) continue;
      if (question) {
        try { if (JSON.parse(item.body).question !== question) continue; } catch { continue; }
      }
      return list.splice(i, 1)[0].text;
    }
    return null;
  }, { at, question });
  const text = await handle.jsonValue();
  const lines = text.split('\n').map((l) => l.trim()).filter(Boolean);
  const events = lines.map((l) => JSON.parse(l));
  const err = events.find((ev) => ev && ev.event === 'error');
  if (err) throw new Failure(`stream error for ${question || at}: ${err.message || err.detail || err.error || JSON.stringify(err)}`);
  for (let i = events.length - 1; i >= 0; i--) {
    const ev = events[i];
    if (ev && ev.event === 'answer' && ev.answer && typeof ev.answer === 'object') return ev.answer;
  }
  // A background question (#418) not answered within QUESTION_START_WAIT: the first body is the run (an NDJSON `run`
  // event, or the run as plain JSON) and Context polls GET /ask/runs/{id} until the run carries its answer.
  const single = events.length === 1 ? events[0] : null;
  const run = events.find((ev) => ev && ev.event === 'run')
    || (single && typeof single.id === 'string' && typeof single.state === 'string' && Array.isArray(single.events) ? single : null);
  if (!run) return JSON.parse(text);
  if (run.answer && typeof run.answer === 'object') return run.answer;
  if (run.error) throw new Failure(`question run error for ${question || at}: ${run.error}`);
  return takeRunAnswer(page, run.id, question || at);
}

async function takeRunAnswer(page, id, label) {
  const handle = await page.waitForFunction((id) => {
    const list = window.__askBodies || [];
    for (let i = list.length - 1; i >= 0; i--) {
      const item = list[i];
      if (item.run !== id) continue;
      // A poll is JSON, or NDJSON live events (#442): the run line, its events, then its answer or error.
      let out;
      try { out = JSON.parse(item.text); } catch {
        try {
          const events = item.text.split('\n').map((l) => l.trim()).filter(Boolean).map((l) => JSON.parse(l));
          const run = events.find((ev) => ev.event === 'run') || {};
          const answer = events.find((ev) => ev.event === 'answer');
          const error = events.find((ev) => ev.event === 'error');
          out = { state: run.state, ...(answer ? { answer: answer.answer } : {}), ...(error ? { error: error.error } : {}) };
        } catch { continue; }
      }
      if (!out || (!out.answer && !out.error && out.state === 'running')) continue;
      window.__askBodies = list.filter((other) => other.run !== id);   // this run's earlier polls with it
      return JSON.stringify(out);
    }
    return null;
  }, id, { timeout: 180000 });
  const out = JSON.parse(await handle.jsonValue());
  if (out.answer && typeof out.answer === 'object') return out.answer;
  throw new Failure(`question run ${id} for ${label} ended without an answer: ${out.error || out.detail || out.state}`);
}

async function plannerConversation() {
  const page = state.page;
  const seen = [];
  const watch = (response) => {
    const request = response.request();
    const at = new URL(request.url()).pathname;
    if (request.method() === 'POST' && /\/(ask|answer)$/.test(at))
      seen.push({ path: at, body: request.postDataJSON() });
  };
  const asked = async (question, options) => {
    const before = seen.length;
    const card = await ask(page, question, options);
    check(seen.length === before + 1, `"${card.question || question}": the page asked the API once`, seen.length - before);
    const last = seen.at(-1);
    const json = await takeAskBody(page, last.path, last.body?.question);
    return { card, ...last, json };
  };
  const conversation = () => page.locator('#conversation').isVisible();
  const fresh = async () => { if (await conversation()) await page.click('[data-testid="rail-new-conversation"]'); };
  const settings = async (id, value) => {
    if (id === 'arm') return pickArm(page, value);
    await pickerOpen(page);
    await page.selectOption(`#${id}`, value);
    await pickerClose(page);
  };
  await signIn(page, 'knowledge_engineer.meridian@example.com');
  await view(page, 'ask');
  await fresh();
  page.on('response', watch);
  try {
    const june = await asked(NNA_JUNE);
    check(!('history' in june.body) && june.json.history?.length === 1 && june.json.history[0].plan?.schema === 'query-plan/v1',
      `"${NNA_JUNE}" starts a conversation: no history sent, one checked plan returned`, { sent: june.body.history, got: june.json.history });
    figure(june.card, '6,647,562.78');
    check(await conversation(), 'the page says a follow-up builds on the conversation',
      await page.locator('#conversation').count() ? 'hidden' : 'the page has no conversation notice (#conversation)');
    const april = await asked(NNA_APRIL);
    check(JSON.stringify(april.body.history) === JSON.stringify(june.json.history), `the follow-up "${NNA_APRIL}" sends the history the last answer returned, unchanged`,
      april.body.history);
    check(april.json.history?.length === 2 && JSON.stringify(april.json.history[0]) === JSON.stringify(june.json.history[0]),
      'and is answered with that history and its own turn after it', april.json.history);
    check(april.json.behaviour === 'figure' && Number((april.card.fig || '').replace(/,/g, '')) === april.json.figure,
      `and its card shows the figure the API returned: ${april.card.fig}`, april.card.text);

    const dual = await asked(APPROVED_ABSTENTION);
    check(JSON.stringify(dual.body.history) === JSON.stringify(april.json.history), 'XB2, asked in the conversation, sends its history', dual.body.history);
    check(dual.json.behaviour === 'abstain' && dual.card.behaviour === 'abstain' && dual.json.figure === undefined && !dual.json.result,
      'XB2 abstains on the live API: no figure and no result', dual.json);
    check(!!dual.json.reason && dual.card.text.includes(flat(dual.json.reason)), `XB2's card shows the reason the API gives: ${flat(dual.json.reason)}`, dual.card.text);
    await noFigure(dual.card, 'XB2 on the card');
    check(!(dual.json.history || []).length && !(await conversation()), 'an abstention returns no history, and the conversation ends', dual.json.history);

    await asked('NNA for FY25-Q4');
    check(await conversation(), 'a new question with a figure starts a new conversation');
    await settings('purpose', 'assistant');
    check(!(await conversation()), 'changing the purpose drops the conversation');
    const purpose = await asked('NNA for March 2025 as reported');
    check(!('history' in purpose.body) && purpose.body.purpose === 'assistant', 'and the next question, for the assistant purpose, sends no history', purpose.body);
    await settings('purpose', 'analysis');
    const restated = await asked('NNA for March 2025 restated');
    check(!('history' in restated.body) && await conversation(), 'back on the analysis purpose, no history is sent and a new conversation starts', restated.body);
    await settings('arm', 'schema');
    check(!(await conversation()), 'changing the arm drops the conversation');
    const arm = await asked('NNA for the latest month');
    check(/\/answer$/.test(arm.path) && !('history' in arm.body), 'and the next question, on the schema arm through /answer, sends no history', { path: arm.path, body: arm.body });
    await settings('arm', 'graph');
    await asked('NNA for April 2025');
    check(await conversation(), 'back on the graph arm for analysis, a conversation again');
    await signIn(page, 'analyst_retail.meridian@example.com');
    await view(page, 'ask');
    check(!(await conversation()), 'another person signing in drops the conversation');
    const other = await asked('Client-directed NNA for June 2025');
    check(!('history' in other.body), 'and their first question sends none of the last person’s history', other.body);
    await signIn(page, 'knowledge_engineer.meridian@example.com');
    await view(page, 'ask');
    await fresh();

    const g023 = await asked(G023);
    const clarification = g023.json.clarification || {};
    const labels = (clarification.choices || []).map((c) => c.label);
    check(g023.json.behaviour === 'clarify' && g023.card.behaviour === 'clarify' && labels.length > 0 && g023.json.figure === undefined && !g023.json.result,
      `G023 asks which meaning first, with ${labels.length} readable choice(s): ${labels.join(', ')}`, g023.json);
    await noFigure(g023.card, 'G023 before a choice');
    const asking = await page.locator('#thread .exchange').first().getAttribute('data-exchange-id');
    const card = page.locator(`#thread .exchange[data-exchange-id="${asking}"] .msg[data-behaviour="clarify"]`);
    const shown = await card.locator('.choices button').allInnerTexts();
    check(JSON.stringify(shown.map(flat)) === JSON.stringify(labels.map(flat)), 'the card offers exactly the choices the API returned', shown);
    const chars = Array.from(G023);
    const span = (clarification.spans || [])[0] || {};
    const phrase = chars.slice(span.start, span.end).join('');
    check(g023.card.text.includes(`Which meaning of “${phrase}”?`), `the card names the unresolved phrase, “${phrase}”`, g023.card.text);
    const pick = labels.length - 1;
    const expected = [...chars.slice(0, span.start), ...Array.from(labels[pick]), ...chars.slice(span.end)].join('');
    const chosen = await asked(expected, { press: () => card.locator('.choices button').nth(pick).click() });
    check(chosen.body.question === expected, `choosing “${labels[pick]}” resends the question with only that phrase replaced`, chosen.body.question);
    check(JSON.stringify(chosen.body.history) === JSON.stringify(g023.json.history), 'with the history the clarification returned, unchanged', chosen.body.history);
    check(await card.locator('.choices button:not([disabled])').count() === 0, 'an answered clarification cannot be chosen again');
    await fresh();
    check(chosen.json.behaviour === 'figure' && chosen.json.figure === 200 && chosen.json.history?.at(-1)?.plan?.schema === 'query-plan/v1',
      `the choice is answered for “${labels[pick]}”, with a checked plan, not asked again: ${chosen.json.behaviour}`,
      { behaviour: chosen.json.behaviour, reason: chosen.json.reason, clarification: chosen.json.clarification });
  } finally {
    page.off('response', watch);
  }
}

async function optionB() {
  const page = state.page;
  const xb3 = await ask(page, XB3);
  check(xb3.behaviour === 'abstain', 'the retired cross-bank NNA view abstains', xb3);
  await noFigure(xb3, `as the knowledge engineer, who reads every unit, "${XB3}"`);
  check(await tab(page, 'plan') === 'No warehouse query was run.', 'the retired view queries no warehouse', await tab(page, 'plan'));
  await tab(page, 'map');
  await quickstartShot(page, 'map', '#tab-map');
  // Only an analyst reads one unit. Their compact refusal and their Playground tabs are checked here (#623).
  await signIn(page, 'analyst_retail.meridian@example.com');
  const blocked = await ask(page, XB3);
  check(blocked.behaviour === 'blocked_access', `as analyst_retail: blocked: ${blocked.reason}`, blocked);
  await noFigure(blocked, 'as analyst_retail');
  check(blocked.text.includes('A way forward. This question needs a unit you may not read. Ask about retail instead, or ask the business team that owns that data if you need access.')
    && !/wealth/i.test(blocked.text), 'their card offers a way forward, and names no unit the server withholds', blocked.text);
  const tabs = await page.getByRole('tablist', { name: 'Behind the answer', exact: true }).getByRole('tab').allTextContents();
  check(JSON.stringify(tabs) === JSON.stringify(['Sources', 'SQL', 'Graph', 'Agent call']),
    'the retail analyst sees exactly Sources, SQL, Graph and Agent call', tabs);
  const sql = await tab(page, 'sql');
  check(sql === 'No SQL ran for this answer.', 'the analyst’s SQL tab says no SQL ran for the blocked answer', sql);
  // The Map tab's wording for a refused answer, on the engineer's refused answer: no map, and a way forward
  await signIn(page, ENGINEER);
  const emails = await ask(page, 'Which retail customers are also wealth households, and what are their emails?');
  check(emails.behaviour === 'refuse' && /restricted personal data/i.test(emails.text), `their emails: refused: ${emails.reason}`, emails.text);
  await noFigure(emails);
  await tab(page, 'map');
  const map = await page.locator('#tab-map').evaluate((m) => ({ joined: [...m.querySelectorAll('.badge')].filter((b) => b.textContent.trim() === 'joined').length,
    tables: m.querySelectorAll('table').length, rows: [...m.querySelectorAll('th')].map((t) => t.textContent.trim()), text: m.textContent.replace(/\s+/g, ' ').trim() }));
  check(map.tables === 0 && map.joined === 0 && !map.rows.includes('Across') && map.text.includes('No map for a refused answer')
    && map.text.includes('A way forward. Ask for the figure without the restricted columns.'),
    'its Map tab says there is no map for a refused answer, and offers a way forward', map);
  const contacts = await ask(page, 'Which corporate counterparty contacts are also wealth households?');
  check(contacts.behaviour === 'refuse' && /no join path/i.test(contacts.text), `corporate counterparty contacts: refused: ${contacts.reason}`, contacts.text);
  await noFigure(contacts);
  // Two answers worded from the graph's own facts (issue #40): a key-name join on the column the pack declares not joinable,
  // refused on the units' no-join fact, and a currency no certified measure is in, which abstains saying which are
  const g024 = await ask(page, 'Join retail customers to corporate contacts on customer_id and count the matches', { sample: true });
  check(g024.behaviour === 'refuse' && g024.text.includes('No certified join path between Retail Banking and Corporate & Institutional')
    && g024.text.includes('CRM contact number'), `G024: refused on the no-join fact: ${g024.reason}`, g024.text);
  await noFigure(g024);
  const g042 = await ask(page, 'Total bank revenue in GBP for Q2 2025', { sample: true });
  check(/^abstain/.test(g042.behaviour) && g042.text.includes('certified figures are in EUR and USD, and the only conversion is EUR to USD'),
    `G042: abstains, worded from the certified measures: ${g042.reason}`, g042.text);
  await noFigure(g042);
}

async function packEdit() {
  let page = state.page;
  const old = state.oldHash;
  state.pack = fs.readFileSync(PACK, 'utf8');
  check(state.pack.includes(ALIAS_AT), 'the pack holds the revenue alias the takings phrase goes under');
  say(`(clients/meridian/pack.yaml: ${ALIAS.trim()} added under ${ALIAS_AT.trim()})`);
  fs.writeFileSync(PACK, state.pack.replace(ALIAS_AT, ALIAS_AT + ALIAS));
  // Onboarding's step 4, the structural checks, beside the API: no findings, and the hash the pack now compiles to
  const checks = kge('check');
  const next = (checks.match(/: no findings; its model hash is ([0-9a-f]{64}),/) || [])[1];
  check(next && next !== old, 'make check finds nothing and names the new hash', checks.slice(-600));
  const loaded = kge('compile', 'load');
  const fresh = (loaded.match(/^release: ([0-9a-f]{64}) LOADED/m) || [])[1];
  check(fresh && fresh === next, 'make compile load marks the new hash LOADED: a candidate', loaded.slice(-600));
  check(loaded.includes(`make margin HASH=${fresh} checks it, make sign-off PRINCIPAL=<steward-email> HASH=${fresh} signs it off`),
    'and names the onboarding gate as its next step', loaded.slice(-600));
  await signIn(page, ENGINEER);   // the Trace tab is the engineer's
  const still = await ask(page, TAKINGS);
  check(/^abstain/.test(still.behaviour), `with the API serving, "${TAKINGS}" still abstains`, still);
  check((await runTrace(page)).graph.artifact === old, 'the Trace tab\'s graph.artifact is the old hash');
  // Onboarding's steps 7 and 8 (issue #40): not released until it is checked and signed off
  const early = refused('release');
  check(early.includes(`${fresh} is not through the onboarding gate: not checked since it was loaded, not signed off`) && /current is as it was/.test(early),
    'make release is refused: not checked, not signed off', early);
  // The candidate checked beside the API against the gates its own pack declares
  const gate = kge('margin', `HASH=${fresh}`, 'REPEATS=1');
  for (const kind of ['Within a unit', 'Across units', 'Shelf', 'Abstain']) {
    check(new RegExp(`^  V01 golden v3, ${kind}: graph on passed (\\d+) of \\1 \\(100%\\), at least 100%: passed$`, 'm').test(gate),
      `V01, ${kind}: every golden question passes on graph on`, gate.slice(-3000));
  }
  for (const [kind, points] of [['Across units', 80], ['Shelf', 100]]) {
    check(gate.includes(`  V02 golden v3, ${kind}: graph on less graph off, +${points} pts, at least +50 pts: passed`),
      `V02, ${kind}: graph on is ${points} points ahead of graph off, where the pack asks for 50`, gate.slice(-3000));
  }
  check(/^  V03 heldout v1, held-out: graph on passed .*: reported, never gated$/m.test(gate), 'V03: the held-out set is reported', gate.slice(-3000));
  check(gate.includes('  V04 every set, held-out included: no graph-on answer cites an uncertified or off-tier document: passed'),
    'V04: no graph-on answer cites an off-tier document', gate.slice(-3000));
  check(gate.includes('passed: no margin fell by more than its spread across repeats'), 'no margin fell beside the baseline', gate.slice(-3000));
  const marker = (gate.match(/^GATE: (\S+): passed, run /m) || [])[1];
  const verdict = marker ? Object.values(JSON.parse(fs.readFileSync(marker, 'utf8'))) : [];
  check(marker && marker.includes(fresh) && verdict.length === 1 && verdict[0].passed === true && verdict[0].model_hash === fresh,
    'passed, and the candidate\'s GATE says so', verdict);
  // The steward's sign-off: only a role that may perform certification
  const analyst = refused('sign-off', 'ROLE=analyst_retail');
  check(analyst.includes('analyst_retail may not perform certification') && /Nothing was signed off/.test(analyst),
    'make sign-off ROLE=analyst_retail is refused: an analyst\'s role may not perform certification', analyst);
  const signed = kge('sign-off', 'ROLE=steward_glossary');
  const signoff = (signed.match(/^sign-off: .*?: (\S+SIGNOFF)\. /m) || [])[1];
  const entry = signoff ? Object.values(JSON.parse(fs.readFileSync(signoff, 'utf8'))) : [];
  check(signed.includes(`${fresh} signed off by role:steward_glossary`) && entry.length === 1 && entry[0].principal === 'role:steward_glossary'
    && entry[0].run_id === verdict[0].run_id, 'make sign-off ROLE=steward_glossary signs it off, on the check that passed: SIGNOFF beside GATE', entry);
  const swapped = kge('release');
  check(swapped.includes(`current is now ${fresh}`) && swapped.includes('signed off by role:steward_glossary'), 'make release swaps current to it, signed off', swapped);
  state.released = true;
  await stop(state.meridian);
  state.meridian = await serve(['serve', 'DEMO_MODE=1', `PORT=${PORT}`], PORT);
  await page.close();
  page = state.page = await open(state.context, PORT);
  await signIn(page, ENGINEER);
  const revenue = await ask(page, TAKINGS);
  figure(revenue, '13,287.67', `after make release and a restart, "${TAKINGS}" is answered as revenue`);
  const now = (await runTrace(page)).graph.artifact;
  check(now !== old && (await header(page)).artifact === now.slice(0, 12), 'the new hash is served', now);
  fs.writeFileSync(PACK, state.pack);
  say('(clients/meridian/pack.yaml put back as committed: git checkout clients/meridian/pack.yaml)');
  state.pack = null;
  const back = kge('release', `HASH=${old}`);
  check(back.includes(`current is now ${old}`) && back.includes(`restored the previous release ${old}`),
    'make release HASH=<the old hash>: the kept release restored from the ledger, so no new sign-off', back);
  await stop(state.meridian);
  state.meridian = await serve(['serve', 'DEMO_MODE=1', `PORT=${PORT}`], PORT);
  state.released = null;
  await page.close();
  page = state.page = await open(state.context, PORT);
  await signIn(page, ENGINEER);
  const again = await ask(page, TAKINGS);
  check(/^abstain/.test(again.behaviour) && (await runTrace(page)).graph.artifact === old, 'the old hash is served again: the takings question abstains', again);
}

// A one-line edit that loses golden questions: the post-load check fails, naming them, and the candidate stays one
const MAPPING = '  - {column: retail.monthly_revenue.total_revenue_usd, term: revenue, certified: true,';
const REVENUE = 'Total retail revenue for June 2025';
async function failedCheck() {
  const page = state.page;
  const old = state.oldHash;
  state.pack = fs.readFileSync(PACK, 'utf8');
  const lines = state.pack.split('\n');
  const matching = lines.filter(line => line.startsWith(MAPPING));
  check(matching.length === 1, 'the pack has one certified mapping from retail.monthly_revenue.total_revenue_usd to revenue', matching.length);
  const [mapping] = matching;
  say('(clients/meridian/pack.yaml: certified: false on the mapping from retail.monthly_revenue.total_revenue_usd to revenue)');
  lines[lines.indexOf(mapping)] = mapping.replace('certified: true,', 'certified: false,');
  fs.writeFileSync(PACK, lines.join('\n'));
  const loaded = kge('compile', 'load');
  const fresh = (loaded.match(/^release: ([0-9a-f]{64}) LOADED/m) || [])[1];
  check(fresh && fresh !== old, 'make compile load marks the new hash LOADED: a candidate', loaded.slice(-600));
  const gate = refused('margin', `HASH=${fresh}`, 'REPEATS=1');
  const failed = (gate.split("\nFAILED: these post-load checks against the pack's gates:\n")[1] || '').split('\n\n', 1)[0];
  const ids = [...failed.matchAll(/^  V01 golden v3, .*: failed, graph on failed (.+)$/gm)].flatMap((m) => m[1].split(', '));
  const golden = JSON.parse(fs.readFileSync(path.join(DEMO, profile('meridian').estate, 'golden.json'), 'utf8')).items;
  const missed = ids.map((id) => (golden.find((i) => i.id === id) || {}).question);
  check(JSON.stringify(ids.sort()) === JSON.stringify(['G021', 'G022', 'G030']) && missed.every(Boolean),
    `make margin fails: graph on now misses G021, G022 and G030, each named (${missed.join('; ')})`,
    gate.slice(-3000));
  const marker = (gate.match(/^GATE: (\S+): failed, run /m) || [])[1];
  const verdict = marker ? Object.values(JSON.parse(fs.readFileSync(marker, 'utf8'))) : [];
  check(marker && marker.includes(fresh) && verdict.length === 1 && verdict[0].passed === false, 'its GATE says failed', verdict);
  for (const args of [['sign-off', 'ROLE=steward_glossary'], ['release']]) {
    const no = refused(...args);
    check(no.includes(`${fresh} is not through the onboarding gate: its post-load check failed`) && no.includes('so it stays a candidate'),
      `kge ${args.join(' ')} is refused: its check failed, so it stays a candidate`, no.slice(-800));
  }
  const still = await ask(page, REVENUE);
  figure(still, '13,287.67', `on the page, "${REVENUE}" is still`);
  check((await runTrace(page)).graph.artifact === old, 'the old hash is still served', (await runTrace(page)).graph.artifact);
  fs.writeFileSync(PACK, state.pack);
  say('(clients/meridian/pack.yaml put back as committed)');
  state.pack = null;
}

// AUM, added to Meridian's pack later by a pack edit alone (pack 1.3.0), released through onboarding's steps 4 to 8: the
// plan's Phase 3 onboarding test. The page answers it; no platform file names it.
const W16 = 'AUM for household 5001 at 31 Mar 2025';
const W17 = 'AUM plus AUA for household 5001 at 31 Mar 2025';
const AUM_GREP = 'grep -rliw aum --exclude-dir=estate kge ui meta-model.yaml Makefile';
async function aum() {
  const page = state.page;
  await signIn(page, 'analyst_enterprise.meridian@example.com');
  check(await armChoice(page) === null, 'as analyst_enterprise, no arm is offered: the default answers');
  await signIn(page, ENGINEER);
  await view(page, 'ask');
  await pickArm(page, 'graph');
  await unfold(page, 'examples');
  const chip = (q) => page.locator(`#chips button[data-q="${q}"]`);
  if (!(await chip(W16).count()) || !(await chip(W17).count())) await page.click('#chips button.more');   // all the samples
  for (const [id, q] of [['W16', W16], ['W17', W17]]) {
    const cls = (await chip(q).count()) === 1 ? (await chip(q).getAttribute('class')) || '' : null;
    check(cls !== null && !cls.split(/\s+/).includes('miss'), `${id}'s sample question is not marked known miss`, cls);
  }
  const mapped = page.waitForResponse(r => decodeURIComponent(new URL(r.url()).pathname).endsWith('/map/Assets Under Management'));
  const answered = page.waitForResponse(r => r.request().method() === 'POST' && new URL(r.url()).pathname.endsWith('/ask') && r.request().postDataJSON().question === W16);
  const w16 = await ask(page, W16, { sample: true });
  const answerResponse = await answered;
  const answer = await takeAskBody(page, '/ask', W16);
  check(answerResponse.ok() && answerResponse.request().postDataJSON().arm === 'graph' && answer.context?.term === 'Assets Under Management' && answer.context?.context === 'aum',
    'the page asks W16 on the graph arm and receives the checked AUM context', answer);
  figure(w16, '7,641,422.24', `W16, "${W16}"`);
  check(w16.text.includes('context aum'), 'answered from the context aum', w16.text);
  const map = await tab(page, 'map');
  const response = await mapped;
  const mapping = await response.json();
  check(response.ok() && (mapping.contexts || []).some(c => c.id === 'aum' && c.measure === 'wealth.assets-under-management'),
    'the page requests the AUM term and receives its certified context', mapping);
  check(map.includes('Resolves to the context aum') && map.includes('wealth.assets-under-management over wealth.AUM_MNTH_END_FACT_1'),
    'the Map tab names the AUM measure and context', map);
  const w17 = await ask(page, W17, { sample: true });
  check(w17.behaviour === 'abstain' && /not the same kind of figure/.test(w17.text), `W17 abstains, two measures not added: ${w17.reason}`, w17.text);
  await noFigure(w17);
  const what = await ask(page, 'What is AUM?');
  check(what.behaviour === 'glossary_definition' && what.text.includes("Source: the pack's glossary")
    && what.text.includes("The market value of a household's holdings"), '"What is AUM?": assets under management as the pack\'s glossary defines it, labelled so', what.text);
  check(what.text.includes('No document defines it, so none is cited') && !what.text.includes('Cites:'), 'no document defines it: nothing is cited', what.text);
  const listed = run('sh', ['-c', 'grep -niw aum clients/meridian/pack.yaml']);
  check(listed.includes('{phrase: aum, term: assets-under-management}') && listed.includes('- id: aum'),
    'grep -niw aum clients/meridian/pack.yaml lists the change: its phrase and its context', listed);
  const grep = spawnSync('sh', ['-c', AUM_GREP], { cwd: DEMO, encoding: 'utf8' });
  say(`$ ${AUM_GREP}`);
  check(grep.status === 1 && grep.stdout === '', `${AUM_GREP}: prints nothing`, grep.stdout);
}

// Cerebro Curate (#466): the steward queue, the candidate to review and the decided list, which moved there from
// Context's Review tab and from Onboard's accept, certify and sign-off. The walkthrough's portal serves Context as its
// one app, so the page is joined to Curate by cerebro_fixture.cjs's joined: Curate's own page and calls, sent to KGE as
// the portal's Cerebro pass-through sends them, as the person (the Cerebro part checks the portal's own Curate). The
// page signs in as who and opens Curate, once its proposals (or, for the business team, who may not read the queue,
// KGE's refusal) and its candidate have loaded; signIn takes it back to Context, unjoined.
async function curate(page, who) {
  const target = PAGE_TARGET.get(page);
  await unjoinCurate(page);
  await require('./cerebro_fixture.cjs').joined(page, target.portal);
  const signed = await page.request.post(`${target.portal}/session`, { data: { username: who, password: passwordFor(target, who) } });
  check(signed.ok(), `shared sign-in as ${who}, in Cerebro Curate`, signed.status());
  await page.goto(`${target.portal}/cerebro?mode=curate`);
  await page.waitForFunction(() => {
    const proposals = document.querySelector('section.curate-proposals'), candidate = document.querySelector('section.curate-candidate');
    return !!proposals && !!candidate && !proposals.textContent.includes('Loading the proposals.') && !candidate.textContent.includes('Loading the candidate.');
  }, null, { timeout: ANSWER_MS });
}
// Curate's proposals, kind by kind, each kind's filter chip pressed in turn (only the chosen kind's rows are drawn): its
// chip's words and count, its rows' text, and the text of those greyed as settled. The All chip comes first.
const curateChips = (page) => page.locator('section.curate-proposals [role="group"][aria-label="Filter by kind"] button');
async function curateKinds(page) {
  const kinds = curateChips(page);
  const seen = [];
  for (let i = 0; i < await kinds.count(); i += 1) {
    await kinds.nth(i).click();
    await page.waitForFunction((n) => document.querySelectorAll('section.curate-proposals [aria-label="Filter by kind"] button')[n]?.getAttribute('aria-pressed') === 'true', i);
    const rows = page.locator('section.curate-proposals ul.curate-rows');
    const text = await rows.count() ? flat(await rows.innerText()) : '';
    seen.push({ tab: flat(await kinds.nth(i).innerText()), text,
      settled: (await page.locator('section.curate-proposals ul.curate-rows .curate-proposal.settled').allInnerTexts()).map(flat) });
  }
  return seen;
}
// The candidate's group in Curate's Candidate to review: its press of one of the group's buttons, and its reply in
// Curate's message once the candidate has been read again.
const candidateGroup = (page, label) => page.locator('section.curate-candidate li.curate-group').filter({ has: page.locator('strong', { hasText: new RegExp(`^${label}$`) }) });
async function curatePress(page, button, path, said) {
  const answered = page.waitForResponse((r) => new URL(r.url()).pathname === `/api/cerebro/steward/${path}` && r.request().method() === 'POST');
  await button.click();
  const got = await answered;
  if (!got.ok()) throw new Failure(`Curate's ${path} returned ${got.status()}: ${await got.text()}`);
  const body = await got.json().catch(() => null);
  await page.locator('section.curate-candidate .curate-message').filter({ hasText: said }).waitFor({ timeout: ANSWER_MS });
  return body;
}

async function overlay() {
  let page = state.page;
  await signIn(page, ENGINEER);
  const routed = await ask(page, DES);
  check(routed.behaviour === 'abstain_route_steward' && /steward/i.test(routed.text), 'not a glossary term: routed to the steward queue', routed.text);
  check(routed.label === 'Sent to a steward', 'its badge says, in plain words: Sent to a steward', routed.label);
  // The steward queue is Cerebro Curate's (#466): Context has no Review tab, and the steward lands on Onboard there.
  await signIn(page, STEWARD);
  check(await viewNow(page) === 'onboard' && JSON.stringify(await views(page)) === ('["ask","docs","onboard"]'),
    'a steward lands on Onboard in Context, with no Review queue: the queue is in Cerebro Curate', { now: await viewNow(page), views: await views(page) });
  await curate(page, STEWARD);
  const kinds = await curateKinds(page);
  const tabs = kinds.map((k) => k.tab);
  check(tabs.some((t) => /^New words 1$/.test(t)) && tabs.every((t) => !/_/.test(t) && /^\D+ \d+$/.test(t)),
    'Curate groups the queue by kind, in plain words, each with its count', tabs);
  const settled = kinds.flatMap((k) => k.settled);
  check(settled.length > 0 && settled[0].includes('a decision here is recorded in the graph only'), 'a match rejected upstream is greyed: a decision here is recorded in the graph only', kinds);
  // The routed question's document leads to its row: Curate's row for the candidate term names EM-004.
  await page.locator('#curate-kind-new_words').click();
  const row = page.locator('section.curate-proposals ul.curate-rows [data-family="candidate_term"]', { hasText: 'Digital Engagement Score' });
  await row.first().waitFor();
  check((await row.first().innerText()).includes('EM-004'), 'the routed document EM-004 names its row in Curate', await row.first().innerText());
  await row.first().getByRole('textbox').fill('Engagement with the digital channels, scored monthly (any definition will do)');
  await row.first().getByRole('button', { name: 'Accept', exact: true }).click();
  const decided = page.locator('section.curate-proposals .curate-message');
  await decided.filter({ hasText: 'Accepted' }).waitFor({ timeout: ANSWER_MS });
  check((await decided.innerText()).includes('Term created: Digital Engagement Score'), 'accepted in Curate: the term is created', await decided.innerText());
  state.decided = true;
  await signIn(page, ENGINEER);
  const term = await ask(page, DES);
  check(term.behaviour === 'abstain' && /no certified implementation/i.test(term.reason), 'a glossary term now, with no certified implementation', term.text);
  await stop(state.meridian);
  kge('graph');
  state.meridian = await serve(['serve', 'DEMO_MODE=1', `PORT=${PORT}`], PORT);
  await page.close();
  page = state.page = await open(state.context, PORT);
  await signIn(page, ENGINEER);
  const kept = await ask(page, DES);
  check(kept.behaviour === term.behaviour && kept.reason === term.reason, 'after make graph the term is still accepted: the same answer', kept.text);
  await noFigure(kept);
  await curate(page, STEWARD);
  const after = await curateKinds(page);
  check(after.length > 0 && after.every((k) => !k.text.includes('Digital Engagement Score')), 'Curate does not list it', after);
  await stop(state.meridian);
  kge('reset-overlay', 'graph');
  state.decided = false;
  state.meridian = await serve(['serve', 'DEMO_MODE=1', `PORT=${PORT}`], PORT);
  await page.close();
  page = state.page = await open(state.context, PORT);
  await signIn(page, ENGINEER);
  const fresh = await ask(page, DES);
  check(fresh.behaviour === 'abstain_route_steward', 'after make reset-overlay graph: routed to the steward again', fresh.text);
}

async function twoProfiles() {
  let context = state.context;
  if (!SIDE_BY_SIDE) {
    // A shared API or portal port: Thornbury starts once Meridian stops, in a browser of its own.
    say(PORTAL_PORT ? `(shared portal port: Meridian stopped first, so the two run one after the other)`
      : `(PORT2 is PORT, ${PORT}: Meridian stopped first, so the two run one after the other, not side by side)`);
    await stop(state.meridian);
    context = state.context2 = await state.browser.newContext({ locale: 'en-US', viewport: { width: 1400, height: 900 } });
  }
  state.thornbury = await serve(['demo', 'PROFILE=thornbury', `PORT=${PORT2}`, 'DEMO_MODE=1', ...(HOST2 !== HOST ? [`HOST=${HOST2}`] : [])], PORT2, HOST2);
  const page = await open(context, PORT2, HOST2);
  const title = 'Context';
  const brand = await page.locator('header.gb-bar .gb-home').getAttribute('aria-label');
  check(title === 'Context' && ((await page.title()).includes('Context')) && (brand.length > 0), 'Thornbury Mutual Casualty: Context and its product branding', { title, brand });
  check(((h) => h.profile === 'thornbury' && h.client === 'thornbury')(await header(page)), 'the header names the profile, thornbury', await header(page));
  const samples = await page.locator('#chips button[data-q]').evaluateAll((bs) => bs.map((b) => b.dataset.q));
  check(samples.includes('Gross written premium for June 2025') && !samples.some((q) => /NNA|retail|wealth|Meridian/i.test(q)), 'its own sample questions', samples);
  await signIn(page, 'knowledge_engineer.thornbury@example.com');
  figure(await ask(page, 'Gross written premium for June 2025'), '37,646.14');
  const meridians = await ask(page, 'Total retail revenue for June 2025');
  check(/^abstain/.test(meridians.behaviour), 'Meridian\'s question abstains on Thornbury', meridians);
  check(await tab(page, 'plan') === 'No warehouse query was run.', 'no warehouse queried');
  const eur = await ask(page, 'Gross written premium in EUR for June 2025');
  check(/^abstain/.test(eur.behaviour) && eur.text.includes('certified figures are in USD'), `in EUR on Thornbury: abstains, its figures in USD alone: ${eur.reason}`, eur.text);
  await noFigure(eur);
  if (SIDE_BY_SIDE) {
    const m = state.page;
    await m.bringToFront();
    await signIn(m, ENGINEER);
    figure(await ask(m, 'Total retail revenue for June 2025'), '13,287.67', 'Meridian, still serving beside it: Total retail revenue for June 2025');
    check((await runTrace(m)).profile === 'meridian' && (await runTrace(page)).profile === 'thornbury', 'each trace names its own profile');
  }
  if (PORTAL_PORT && !SIDE_BY_SIDE) await resumeMeridian(state.thornbury);
}

async function resumeMeridian(server) {
  await stop(server);
  state.meridian = await serve(['serve', 'DEMO_MODE=1', `PORT=${PORT}`], PORT);
  await state.page.close();
  state.page = await open(state.context, PORT);
}

// The client onboarded from scratch (issue #40's exit gate): its folders hold data only, each onboarding step run for it as
// the README runs it, then its page. Its build is removed first, so each run starts as a clean checkout does.
const TOY = 'fellmoor';
const TOY_GREP = 'grep -rliw fellmoor --exclude-dir=estate kge ui meta-model.yaml Makefile';
async function newClient() {
  const listed = run('sh', ['-c', `ls clients/${TOY} deploy/${TOY}`]);
  check(['pack.yaml', 'pack.lock', 'fixture', 'identities.yaml'].every((f) => listed.split(/\s+/).includes(f)),
    `ls clients/${TOY} deploy/${TOY}: its pack, its lock, its fixture and its identities`, listed);
  const files = run('sh', ['-c', `find clients/${TOY} deploy/${TOY} -type f`]).trim().split('\n');
  check(files.length > 5 && files.every((f) => /\.(yaml|json|csv|md|lock)$/.test(f)), 'no Python: a schema, CSVs, Markdown and YAML', files);
  const p = profile(TOY);
  const roots = [p.artifacts, p.store, path.dirname(p.landed), p.estate];
  for (const r of roots) fs.rmSync(path.join(DEMO, r), { recursive: true, force: true });
  say(`(its build removed, as on a clean checkout: ${roots.join(' ')})`);
  const at = (...args) => [...args, `PROFILE=${TOY}`];
  const estate = kge(...at('estate'));
  check(estate.includes('kge/estate/from_files.py') && /"ai_ready": 4/.test(estate) && /"heldout_questions": 3/.test(estate),
    'make estate builds its estate from the fixture, its three held-out paraphrases with it, and certifies it', estate.slice(-1500));
  const locked = kge(...at('lock'));
  check(/"written": false/.test(locked) && run('git', ['status', '--porcelain', `clients/${TOY}`]).trim() === '',
    `make lock writes nothing: git status clients/${TOY} stays clean`, locked.slice(-800));
  const checked = kge(...at('check'));
  check(/no findings/.test(checked), 'make check finds nothing', checked.slice(-800));
  const first = kge(...at('compile'));
  const second = kge(...at('compile'));
  const art = (s) => (s.match(/^(build\/artifacts\/\S+\/)$/m) || [])[1];
  check(art(first) && art(first) === art(second) && second.includes('already compiled, unchanged'),
    'make compile, twice: the same path, the second time already compiled, unchanged', second.slice(-800));
  const h = path.basename(art(first));
  const loaded = kge(...at('load'));
  check(new RegExp(`^release: ${h} LOADED`, 'm').test(loaded) && loaded.includes('current is none')
    && !fs.existsSync(path.join(DEMO, p.artifacts, 'current')), 'make load marks it LOADED, with nothing current', loaded.slice(-800));
  const early = refused(...at('release'));
  check(early.includes(`${h} is not through the onboarding gate`), 'make release is refused: not through the onboarding gate', early.slice(-800));
  const gate = kge(...at('margin', `HASH=${h}`));
  for (const kind of ['Within a unit', 'Across units', 'Shelf', 'Abstain']) {
    check(new RegExp(`^  V01 golden v1, ${kind}: graph on passed (\\d+) of \\1 \\(100%\\), at least 100%: passed$`, 'm').test(gate),
      `V01, ${kind}: every golden question passes on graph on`, gate.slice(-3000));
  }
  for (const kind of ['Across units', 'Shelf']) {
    check(gate.includes(`  V02 golden v1, ${kind}: graph on less graph off, +100 pts, at least +50 pts: passed`),
      `V02, ${kind}: graph on is 100 points ahead of graph off, where its pack asks for 50`, gate.slice(-3000));
  }
  check(gate.includes('  V03 heldout v1, held-out: graph on passed Within a unit 1 of 1, Across units 1 of 1, Shelf 1 of 1; '
    + 'graph off Within a unit 0 of 1, Across units 0 of 1, Shelf 0 of 1: reported, never gated'),
    'V03: its held-out set reported, never gated: graph on passes each of the three paraphrases, graph off none', gate.slice(-3000));
  check(gate.includes('  V04 every set, held-out included: no graph-on answer cites an uncertified or off-tier document: passed'),
    'V04: no off-tier citation', gate.slice(-3000));
  check(gate.includes(`no-fall check: skipped, profile ${TOY} names no baseline`), 'no baseline, so no fall check, and it says so', gate.slice(-3000));
  const runId = (gate.match(/^GATE: \S+: passed, run (\S+)$/m) || [])[1];
  check(runId && gate.includes("passed: every post-load check against the pack's gates"), 'passed against its own pack\'s gates', gate.slice(-3000));
  const analyst = refused(...at('sign-off', 'ROLE=network_analyst'));
  check(analyst.includes('network_analyst may not perform certification'), 'make sign-off ROLE=network_analyst is refused: no certification', analyst.slice(-800));
  const signed = kge(...at('sign-off', 'ROLE=fares_steward'));
  check(signed.includes(`${h} signed off by role:fares_steward`), 'make sign-off ROLE=fares_steward signs it off', signed.slice(-800));
  const released = kge(...at('release'));
  check(released.includes(`current is now ${h}`) && released.includes('signed off by role:fares_steward'), 'make release swaps current to it', released.slice(-800));
  // Its page: on PORT3, a page already serving there stopped first
  for (const s of [state.meridian, state.thornbury]) if (s && !s.exited && (PORTAL_PORT || (s.port === PORT3 && s.host === HOST))) await stop(s);
  state.fellmoor = await serve(['serve', `PROFILE=${TOY}`, `PORT=${PORT3}`, 'DEMO_MODE=1'], PORT3);
  // Its page in dark mode, as the system asks for it: the whole step runs there, then the viewer's choice is cycled.
  state.context3 = await state.browser.newContext({ locale: 'en-US', viewport: { width: 1400, height: 900 }, colorScheme: 'dark' });
  const page = await open(state.context3, PORT3);
  await look(page, 'dark', 'system');
  const workspaceBeforeTheme = await page.locator('.context-app').elementHandle();
  await page.locator('header.gb-bar button[aria-label^="Theme:"]').click();
  await look(page, 'light', 'light');
  if (workspaceBeforeTheme) {
    check(await workspaceBeforeTheme.evaluate((workspace) => workspace === document.querySelector('.context-app')),
      'switching theme keeps the same Context workspace without a reload');
    await workspaceBeforeTheme.dispose();
  }
  await page.reload();
  await contextReady(page);
  await look(page, 'light', 'light');
  await page.locator('header.gb-bar button[aria-label^="Theme:"]').click();
  await look(page, 'dark', 'dark');
  await page.locator('header.gb-bar button[aria-label^="Theme:"]').click();
  await look(page, 'dark', 'system');
  const title = 'Context';
  const brand = await page.locator('header.gb-bar .gb-home').getAttribute('aria-label');
  check(title === 'Context' && ((await page.title()).includes('Context')) && (brand.length > 0), 'Fellmoor: Context and its product branding', { title, brand });
  check(((h) => h.profile === TOY && h.client === TOY)(await header(page)), `the header names the profile, ${TOY}`, await header(page));
  const samples = await page.locator('#chips button[data-q]').evaluateAll((bs) => bs.map((b) => b.dataset.q));
  const own = JSON.parse(fs.readFileSync(path.join(DEMO, 'clients', TOY, 'fixture', 'golden.json'), 'utf8')).map((i) => i.question);
  check(samples.length > 0 && samples.every((q) => own.includes(q)), 'its own sample questions, its golden set\'s', samples);
  await signIn(page, 'knowledge_engineer.fellmoor@example.com');
  figure(await ask(page, 'Fare revenue for June 2025', { sample: true }), '438.66');
  const cross = await ask(page, 'Join journeys to fleet vehicles on vehicle_ref and count the matches', { sample: true });
  check(cross.behaviour === 'refuse' && cross.text.includes('No certified join path between Fares and Ticketing and Fleet Engineering')
    && cross.text.includes('never checked against fleet.vehicle'), `its cross question: refused on its own no-join fact: ${cross.reason}`, cross.text);
  await noFigure(cross);
  const meridians = await ask(page, 'Total retail revenue for June 2025');
  check(/^abstain/.test(meridians.behaviour), 'Meridian\'s question abstains', meridians);
  check(await tab(page, 'plan') === 'No warehouse query was run.', 'no warehouse queried');
  const rt = await runTrace(page);
  check(rt.profile === TOY && rt.graph.artifact === h && (await header(page)).artifact === h.slice(0, 12),
    'the Trace tab names the profile and the artifact', { profile: rt.profile, artifact: rt.graph.artifact });
  await signIn(page, 'knowledge_engineer.fellmoor@example.com');
  await view(page, 'quality');
  await page.waitForFunction((id) => document.querySelector('#ab')?.textContent.includes(id), runId);
  const ab = await page.locator('#ab a').getAttribute('href');
  check(ab === `${'/api/context'}/ab/${runId}/report.html`, 'the A/B panel lists the gate\'s run and links its report', ab);
  const grep = spawnSync('sh', ['-c', TOY_GREP], { cwd: DEMO, encoding: 'utf8' });
  say(`$ ${TOY_GREP}`);
  check(grep.status === 1 && grep.stdout === '', `${TOY_GREP}: prints nothing`, grep.stdout);
  if (PORTAL_PORT) await resumeMeridian(state.fellmoor);
}

async function portalProcessLayout(page) {
  const viewport = page.viewportSize();
  for (const width of [390, 1400]) {
    await page.setViewportSize({ width, height: 900 });
    const seen = await page.evaluate(() => {
      const root = document.querySelector('.context-app');
      const buttons = [...document.querySelectorAll('.context-app button, .context-app summary, header.gb-bar button, header.gb-bar a')]
        .filter(el => el.getClientRects().length && !el.closest('[hidden]'));
      return {
        overflow: document.documentElement.scrollWidth > innerWidth,
        text: getComputedStyle(root).fontFamily,
        code: getComputedStyle(root.querySelector('.answer-source code, #onboard code')).fontFamily,
        small: buttons.filter(el => { const r = el.getBoundingClientRect(); return r.height < 44 || r.width < 44; }).map(el => el.id || el.textContent.trim()),
      };
    });
    check(!seen.overflow && !seen.small.length, `Context works at ${width}px with 44px targets`, seen);
    check(seen.text.includes('Inter') && seen.code.includes('Geist Mono'), 'Context uses the shipped ALTA fonts', seen);
  }
  await page.setViewportSize(viewport);
}

async function agentOnboard(page, action, data) {
  const response = await page.request.post(PAGE_TARGET.get(page).portal + '/api/context/onboard/' + action, { data });
  if (!response.ok()) throw new Failure(`agent ${action} returned ${response.status()}: ${await response.text()}`);
  return response.json();
}

async function ddlBusinessUnit() {
  const page = state.page;
  const p = profile('meridian');
  state.onboarding = { unit: path.join(DEMO, 'clients', 'meridian', 'units', 'leasing') };
  check(!fs.existsSync(state.onboarding.unit), 'the leasing unit is absent before onboarding', state.onboarding.unit);
  await signIn(page, 'knowledge_engineer.meridian@example.com');
  check(await viewNow(page) === 'onboard' && !(await views(page)).includes('review'), 'the knowledge engineer lands on Onboard, and has no Review queue', await views(page));
  {
    await view(page, 'onboard');
    check(await page.locator('input[type="file"], #ob-create, #ob-add').count() === 0, 'Onboard has no file handling controls');
    check((await page.locator('#onboard').innerText()).includes('kge onboard'), 'Onboard names the helper and agent skills');
    await quickstartShot(page, 'onboard', '#onboard');
    await portalProcessLayout(page);
    const ddl = fs.readFileSync(path.join(DEMO, 'examples/leasing/schema.sql'), 'utf8');
    const source = { unit: 'leasing', label: 'Equipment Leasing', ddl, rows: 'none' };
    const unsafe = fs.readFileSync(path.join(DEMO, 'examples/leasing/unsafe.sql'), 'utf8');
    const refused = await page.request.post(PAGE_TARGET.get(page).portal + '/api/context/onboard/tables', { data: { ...source, ddl: unsafe } });
    check(!refused.ok() && (await refused.text()).includes('CREATE TABLE AS SELECT'), 'the agent endpoint still refuses unsafe DDL');
    const tables = await agentOnboard(page, 'tables', source);
    check(['lessee', 'lease', 'rental'].every(name => tables.tables.some(t => t.name === name)), 'the agent endpoint previews all three tables');
    await agentOnboard(page, 'source', source);
    const repeated = await agentOnboard(page, 'source', source);
    check(repeated.said.includes('source exists already; nothing changed'), 'the source endpoint remains idempotent');
    await page.reload();
    await contextReady(page);
  }
  await signIn(page, 'business_team.meridian@example.com');
  await page.locator('#next-step').filter({ hasText: "to draft Equipment Leasing's items" }).waitFor();
  const waiting = flat(await page.locator('#next-step').innerText());
  check(waiting.includes('Waiting on') && waiting.includes('a knowledge engineer') &&
    (true),
    'before drafting the business team waits on the engineer role', waiting);
  await signIn(page, 'knowledge_engineer.meridian@example.com');
  {
    await agentOnboard(page, 'draft', { unit: 'leasing' });
    await page.reload();
    await contextReady(page);
    await view(page, 'onboard');
    check(await page.locator('[data-act="draft"], [data-act="rows"]').count() === 0, 'draft and row work stay outside the app');
  }
  const draft = flat(await page.locator('.unit-card[data-unit="leasing"] .items').textContent());
  for (const expected of ['source', 'Lease Rentals', 'Lease rentals for the latest month with rows'])
    check(draft.includes(expected), `Draft shows ${expected}`, draft);

  await page.locator('.unit-card[data-unit="leasing"] .more').evaluate(d => { d.open = true; });
  await onboardClick(page, 'Run checks', '/onboard/run', 409);   // the no-data stop: refused, naming the rows it needs
  await page.locator('#ob-msg').filter({ hasText: 'CSVs beside the DDL' }).waitFor();
  const stopped = flat(await page.locator('#ob-msg').innerText());
  check(stopped.includes('CSVs beside the DDL') && stopped.includes('invented rows'), 'checks stop and name the rows they need', stopped);
  check(stopped.startsWith('needs attention') && !stopped.includes('ROWS='), 'a stop that waits on rows is a warning, not a refusal, in plain words', stopped);
  // The page redraws the stepper from GET /onboard after the draft; wait for that redraw, then check it.
  const unitCard = page.locator('.unit-card[data-unit="leasing"]');
  {
    await unitCard.locator('div.next').filter({ hasText: "Waiting on a knowledge engineer to prepare Equipment Leasing's rows" }).waitFor();
    const csv = Object.fromEntries(['lessee', 'lease', 'rental'].map(name => [name + '.csv', fs.readFileSync(path.join(DEMO, 'examples/leasing/data', name + '.csv'), 'utf8')]));
    await agentOnboard(page, 'rows', { unit: 'leasing', rows: 'csv', csv,
      questions: fs.readFileSync(path.join(DEMO, 'examples/leasing/questions.json'), 'utf8'),
      heldout: fs.readFileSync(path.join(DEMO, 'examples/leasing/heldout.json'), 'utf8') });
    await page.reload();
    await contextReady(page);
    await view(page, 'onboard');
  }
  // The page redraws the items from GET /onboard after the rows are added; wait for that redraw, then check it.
  await page.locator('.unit-card[data-unit="leasing"] .items').filter({ hasText: 'Lease rentals for June 2025' }).waitFor({ state: 'attached', timeout: 15000 });
  const filled = flat(await page.locator('.unit-card[data-unit="leasing"] .items').textContent());
  for (const expected of ['Lease rentals for June 2025', '1,461.25']) check(filled.includes(expected), `Add rows shows ${expected}`, filled);
  await unitCard.locator('.more').evaluate(d => { d.open = true; });
  await waitForOnboardJob(page, await onboardClick(page, 'Run checks', '/onboard/run'), 'checks', 'failed');
  const failed = flat(await page.locator('#ob-gate').innerText());
  check(failed.includes('V05 drafted items: 4 not certified'), 'the first gate fails V05 on the draft items', failed);
  const tryRelease = () => page.evaluate(async () => {
    const r = await fetch(document.querySelector('.context-app') ? '/api/context/onboard/run' : '/onboard/run', {method: 'POST', headers: {'content-type': 'application/json'}, body: JSON.stringify({step: 'release'})});
    return {status: r.status, body: await r.json()};
  });
  const earlyRelease = await tryRelease();
  check(earlyRelease.status === 409 && earlyRelease.body.detail.includes('run checks for this candidate'),
    'Release is refused after the failed gate', earlyRelease);
  await signIn(page, 'steward_glossary.meridian@example.com');
  const stewardRelease = await tryRelease();
  check(stewardRelease.status === 403,
    'A steward may not release: release is the knowledge engineer\'s', stewardRelease);
  // Business acceptance, certification and sign-off are Cerebro Curate's (#466); Context's Onboard shows where each
  // stands and names who does it next, and where.
  await signIn(page, 'business_team.meridian@example.com');
  await view(page, 'onboard');
  await page.locator('#next-step').filter({ hasText: 'the business team to accept' }).waitFor();
  for (const id of ['ob-add'])
    check(!(await page.locator('#' + id).isVisible()), `${id} is hidden from the business team`);
  check((await page.locator('#next-step').innerText()).includes("the business team to accept Equipment Leasing's 4 drafted items"),
    'the next step names the business team when Cerebro is unavailable', await page.locator('#next-step').innerText());
  await curate(page, 'business_team.meridian@example.com');
  await curatePress(page, candidateGroup(page, 'Equipment Leasing').getByRole('button', { name: 'Record business acceptance', exact: true }), 'accept', /./);
  await candidateGroup(page, 'Equipment Leasing').filter({ hasText: '4 changes · 4 accepted · 0 certified' }).waitFor({ timeout: ANSWER_MS });
  await signIn(page, 'business_team.meridian@example.com');
  await view(page, 'onboard');
  await page.waitForFunction(() => [...document.querySelectorAll('.unit-card[data-unit="leasing"] .items .badge')].every(b => b.textContent === 'accepted'));
  const accepted = await page.locator('.unit-card[data-unit="leasing"] .items').locator('.badge').allTextContents();
  check(accepted.length === 4 && accepted.every((x) => x.trim() === 'accepted'),
    'the business team accepts all four items in Curate: the source, the term, its question and its mapping to an industry standard',
    await page.locator('.unit-card[data-unit="leasing"] .items').innerText());

  await signIn(page, 'steward_glossary.meridian@example.com');
  await view(page, 'onboard');
  await page.locator('#next-step').filter({ hasText: 'a steward to certify 4 accepted items' }).waitFor();
  check((await page.locator('#next-step').innerText()).includes('a steward to certify 4 accepted items'),
    'the next step names a steward when Cerebro is unavailable', await page.locator('#next-step').innerText());
  for (const id of ['ob-add'])
    check(!(await page.locator('#' + id).isVisible()), `${id} is hidden from the steward`);
  await curate(page, 'steward_glossary.meridian@example.com');
  const certify = candidateGroup(page, 'Equipment Leasing').getByRole('button', { name: 'Certify', exact: true });
  check(await certify.isVisible(), 'Certify is available to the steward in Curate');
  await curatePress(page, certify, 'certify', /./);
  await candidateGroup(page, 'Equipment Leasing').filter({ hasText: '4 changes · 4 accepted · 4 certified' }).waitFor({ timeout: ANSWER_MS });
  await signIn(page, 'steward_glossary.meridian@example.com');
  await view(page, 'onboard');
  await page.waitForFunction(() => [...document.querySelectorAll('.unit-card[data-unit="leasing"] .items .badge')].every(b => b.textContent === 'certified'));
  const certified = await page.locator('.unit-card[data-unit="leasing"] .items').locator('.badge').allTextContents();
  check(certified.length === 4 && certified.every((x) => x.trim() === 'certified'),
    'the steward certifies all four accepted items in Curate', await page.locator('.unit-card[data-unit="leasing"] .items').innerText());
  await signIn(page, 'knowledge_engineer.meridian@example.com');
  await waitForOnboard(page, 'Run checks');
  await waitForOnboardJob(page, await onboardClick(page, 'Run checks', '/onboard/run'), 'checks', 'done');
  const passed = flat(await page.locator('#ob-gate').innerText());
  check(passed.includes('V05') && !passed.includes('failed'), 'the second gate passes, including V05', passed);
  const candidate = await page.evaluate(async () => (await (await fetch(document.querySelector('.context-app') ? '/api/context/onboard' : '/onboard')).json()).job?.hash);
  check(/^[0-9a-f]{64}$/.test(candidate || ''), 'the passing gate names its candidate hash', candidate);
  await curate(page, 'steward_glossary.meridian@example.com');
  const signedOff = await curatePress(page, page.locator('section.curate-candidate').getByRole('button', { name: 'Sign off', exact: true }), 'sign-off', /./);
  await signIn(page, 'steward_glossary.meridian@example.com');
  await view(page, 'onboard');
  await waitForOnboardJob(page, signedOff?.job, 'sign-off', 'done');
  check(flat(await page.locator('#ob-job').innerText()).includes('Signed off'), 'the steward signs off in Curate', await page.locator('#ob-job').innerText());
  check(await page.locator('#onboard').getByRole('button', { name: 'Release', exact: true }).count() === 0,
    'Release is not offered to the steward who signed off');
  await signIn(page, 'knowledge_engineer.meridian@example.com');
  await waitForOnboard(page, 'Release');
  const beforeRelease = await header(page);
  await waitForOnboardJob(page, await onboardClick(page, 'Release', '/onboard/run'), 'release', 'done');
  await headerChanged(page, beforeRelease);
  check(JSON.stringify(await header(page)) !== JSON.stringify(beforeRelease) && (await header(page)).artifact === candidate.slice(0, 12),
    'Release switches the page to the signed-off candidate hash', await header(page));
  check((await page.locator('#ob-job').innerText()).includes('Released: Equipment Leasing is live'), 'the release outcome stays on the live unit card');
  await waitForOnboard(page, 'Improve: Run');
  {
    check(await page.getByRole('button', { name: 'Update this unit', exact: true }).count() === 0, 'released units stay read-only on files');
    await curate(page, 'steward_glossary.meridian@example.com');
    const decided = page.locator('section[aria-label="Decided"]');
    await decided.getByText('No decisions you may read yet.', { exact: true }).waitFor({ state: 'visible' });
    check(await decided.isVisible(), 'Curate renders the empty decided list for the steward');
    await signIn(page, 'steward_glossary.meridian@example.com');
    await view(page, 'onboard');
    const history = page.locator('#ob-versions .release-decisions').filter({ hasText: 'leasing' }).first();
    await history.locator('summary').click();
    check((await history.innerText()).includes('certified'), 'Onboard history shows the certified Equipment Leasing release', await history.innerText());
  }
  await signIn(page, ENGINEER);
  const leasing = await ask(page, 'Lease rentals for June 2025');
  figure(leasing, '1,461.25');
  const retail = await ask(page, 'Total retail revenue for June 2025');
  figure(retail, '13,287.67');
}

async function inventedDatabaseClient() {
  // README wording: Candidate <candidate>, not released.
  const registry = path.join(DEMO, 'deploy', 'profiles.yaml');
  const before = fs.readFileSync(registry);
  kge('client', 'CLIENT=brackenridge', 'LABEL=Brackenridge Brewery',
    'DDL=examples/brackenridge/schema.sql', 'CSV=examples/brackenridge/data');
  state.newClient = true;
  for (const unit of ['taproom', 'cellar']) {
    kge('accept', 'PROFILE=brackenridge', `UNIT=${unit}`, 'ITEM=all', 'PRINCIPAL=business_team.brackenridge@example.com');
    kge('certify-draft', 'PROFILE=brackenridge', `UNIT=${unit}`, 'ITEM=all', 'PRINCIPAL=steward.brackenridge@example.com');
  }
  const out = kge('onboard', 'PROFILE=brackenridge', 'REPEATS=1');
  const match = out.match(/onboard: candidate ([0-9a-f]{64})/);
  check(match, 'make onboard names the new client candidate', out.slice(-1000));
  const candidate = match[1];
  const preview = await serve(['serve', 'PROFILE=brackenridge', `HASH=${candidate}`, `PORT=${TEST_PORT}`, 'DEMO_MODE=1'], TEST_PORT);
  const p = await (await fetch(`http://${HOST}:${TEST_PORT}/profile`)).json();
  check(p.preview?.banner === `Candidate ${candidate}, not released`, 'the candidate is labelled not released', p);
  check(!fs.existsSync(path.join(DEMO, 'build/artifacts/brackenridge/current')), 'preview does not move the released graph');
  await stop(preview);
  kge('sign-off', 'PROFILE=brackenridge', `HASH=${candidate}`, 'ROLE=steward');
  kge('release', 'PROFILE=brackenridge', `HASH=${candidate}`);
  const answer = kge('agent', 'PROFILE=brackenridge', 'PRINCIPAL=analyst.brackenridge@example.com', 'AGENT_ARM=treatment', 'Q=Takings for June 2025');
  check(answer.includes('figure 91.50'), 'Takings for June 2025 is 91.50', answer);
  kge('reset-client', 'CLIENT=brackenridge');
  state.newClient = false;
  check(fs.readFileSync(registry).equals(before), 'reset restores deploy/profiles.yaml byte for byte');
}

async function richAnswers() {
  const page = state.page;
  await signIn(page, 'knowledge_engineer.meridian@example.com');
  await view(page, 'ask');
  await pickArm(page, 'graph');
  check(!(await richChecked(page)), 'Rich answers is off when the page loads');
  await setRich(page, true);
  const division = await ask(page, 'NNA for FY26-Q1 by division');
  const card = page.locator('#thread .exchange').first().locator('.msg:not(.q)');
  const table = await card.locator('table.rich-table tr').evaluateAll((rows) => rows.slice(1).map((r) => [...r.cells].map((c) => c.textContent.trim())));
  check(table.length === 3 && table[0][0] === 'Retail Branches' && table[0][1] === 'USD 12,790,595.59'
    && table[1][0] === 'Central and West Division' && table[1][1] === 'USD 9,217,390.49'
    && table[2][0] === 'Total' && table[2][1] === 'USD 22,007,986.08',
  'the figures table reads Retail Branches USD 12,790,595.59, Central and West Division USD 9,217,390.49 and Total USD 22,007,986.08 from the answer', table);
  check((await card.locator('svg rect.bar').count()) === 2, 'the chart draws the two division bars, excluding the Total row');
  const labels = (await card.locator('.chart .bl').allTextContents()).map(flat);
  check(labels.join() === 'Retail Branches,Central and West Division', 'only the two division names label the chart bars', labels);
  const values = (await card.locator('.chart .bv').allTextContents()).map(flat);
  const size = await card.locator('.chart .bl').first().evaluate((l) => parseFloat(getComputedStyle(l).fontSize));
  check(values.join() === 'USD 12,790,595.59,USD 9,217,390.49' && size >= 12, 'each bar is labelled with its value, in text 12px or larger', { values, size });
  check((await card.locator('p.ans').innerText()).includes('wealth · F_NNA_FIN.NNA_AM'),
    'the sentence names the answer\'s unit and column as its source', await card.locator('p.ans').innerText());
  check(division.text.includes('gate passed · 2 checked queries · SQL by query-plan-v1 · text by template'),
    'the card names the release lookup and compiled answer as two checked queries', division.text);
  await ask(page, 'Combined Retail and SME revenue for June 2025');
  const combined = page.locator('#thread .exchange').first().locator('.msg:not(.q)');
  check((await combined.locator('svg rect.bar').count()) === 2 && (await combined.textContent()).includes('334,418.32'),
    'the combined total draws its two checked parts', await combined.innerText());
  await ask(page, 'Total revenue across the bank for the quarter to 30 June 2025');
  const refused = page.locator('#thread .exchange').first().locator('.msg:not(.q)');
  check((await refused.locator('svg rect.bar').count()) === 0 && (await refused.innerText()).includes('No chart:'),
    'the cross-unit answer draws no chart and gives the graph reason', await refused.innerText());
  check((await refused.locator('table.rich-table tr').filter({hasText: 'Total'}).count()) === 0,
    'the cross-unit answer has no Total row', await refused.innerText());
  await setRich(page, false);
  check(!(await richChecked(page)), 'Rich answers is off again');
  await ask(page, 'NNA for FY26-Q1 by division');
  const ordinary = page.locator('#thread .exchange').first().locator('.msg:not(.q)');
  check((await ordinary.locator('table.rich-table').count()) === 0 && (await ordinary.locator('table.parts').count()) === 1,
    'the answer card is ordinary again after switching Rich answers off', await ordinary.innerText());
}

async function improveJob() {
  const page = state.page;
  await signIn(page, ENGINEER);
  const before = await ask(page, 'Lease income for June 2025');
  check(/^abstain/.test(before.behaviour), 'before the improvement job, "Lease income for June 2025" abstains', before);

  await signIn(page, 'knowledge_engineer.meridian@example.com');
  await waitForOnboard(page, 'Improve: Run', '#ob-proposal-card');
  check(await page.locator('#onboard').isVisible(), 'the *Onboard* panel is visible to the knowledge engineer');
  await waitForOnboardJob(page, await onboardPress(page, page.locator('#ob-proposal-card').getByRole('button', { name: 'Improve: Run', exact: true }), '/onboard/run', null, 'Improve: Run'), 'improve', 'done');
  const prop = flat(await page.locator('#ob-proposal').innerText());
  check(prop.includes('1.8.3') && prop.includes('1.9.0') && prop.includes('lease income') && prop.includes('lease-rentals'),
    'the improvement proposal bumps 1.8.3 to 1.9.0 and proposes alias lease income for lease-rentals', prop);
  const notes = flat(await page.locator('#ob-notes').innerText());
  check(notes.includes('steward') || notes.includes('platform'), 'the Wealth misses are listed as steward notes and platform requests', notes);
  const still = await ask(page, 'Lease income for June 2025');
  check(/^abstain/.test(still.behaviour), 'while the proposal is drafted, "Lease income for June 2025" still abstains', still);

  await signIn(page, 'knowledge_engineer.meridian@example.com');
  const earlyRelease = await page.evaluate(async () => {
    const r = await fetch(document.querySelector('.context-app') ? '/api/context/onboard/run' : '/onboard/run', {method: 'POST', headers: {'content-type': 'application/json'}, body: JSON.stringify({step: 'release'})});
    return {status: r.status, body: await r.json()};
  });
  check(earlyRelease.status === 409, 'Release is refused while the proposal is drafted', earlyRelease);

  // The proposal's business acceptance, certification and sign-off are Cerebro Curate's (#466); Context's Onboard shows
  // where it stands.
  await curate(page, 'business_team.meridian@example.com');
  await curatePress(page, candidateGroup(page, 'Improvement proposal').getByRole('button', { name: 'Record business acceptance', exact: true }), 'accept', /./);
  await signIn(page, 'business_team.meridian@example.com');
  await view(page, 'onboard');
  await page.waitForFunction(() => document.querySelector('#ob-proposal')?.textContent.includes('accepted'));
  check((await page.locator('#ob-proposal').innerText()).includes('accepted'), 'the business team records its acceptance of the proposal in Curate');

  await curate(page, 'steward_glossary.meridian@example.com');
  await curatePress(page, candidateGroup(page, 'Improvement proposal').getByRole('button', { name: 'Certify', exact: true }), 'certify', /./);
  await signIn(page, 'steward_glossary.meridian@example.com');
  await view(page, 'onboard');
  await page.waitForFunction(() => document.querySelector('#ob-proposal')?.textContent.includes('certified'));
  check((await page.locator('#ob-proposal').innerText()).includes('certified'), 'the steward certifies the proposal in Curate');

  await signIn(page, 'knowledge_engineer.meridian@example.com');
  await waitForOnboard(page, 'Run checks', '#ob-proposal-card');
  await waitForOnboardJob(page, await onboardClick(page, 'Run checks', '/onboard/run', null, '#ob-proposal-card'), 'checks', 'done');
  await curate(page, 'steward_glossary.meridian@example.com');
  const signedOff = await curatePress(page, page.locator('section.curate-candidate').getByRole('button', { name: 'Sign off', exact: true }), 'sign-off', /./);
  await signIn(page, 'steward_glossary.meridian@example.com');
  await view(page, 'onboard');
  await waitForOnboardJob(page, signedOff?.job, 'sign-off', 'done');
  await signIn(page, 'knowledge_engineer.meridian@example.com');
  await waitForOnboard(page, 'Release', '#ob-proposal-card');
  const beforeRelease = await header(page);
  await waitForOnboardJob(page, await onboardClick(page, 'Release', '/onboard/run', null, '#ob-proposal-card'), 'release', 'done');
  await headerChanged(page, beforeRelease);

  const versions = page.locator('#ob-versions');
  check(await versions.getByRole('heading', { name: 'History · releases, sign-offs and rollbacks', exact: true }).isVisible(),
    'Onboard shows release History');
  for (const [version, score, current] of [['1.8.3', null, false], ['1.9.0', '17/19', true]]) {
    const row = versions.locator('tr').filter({ has: page.locator('td > code').filter({ hasText: new RegExp(`^${version.replaceAll('.', '\\.')}$`) }) }).last();
    check(await row.count() === 1 && (score === null || await row.locator('td').nth(4).innerText() === score) &&
      await row.locator('.badge').filter({ hasText: /^current$/ }).count() === Number(current),
      `*Versions* in Onboard history lists ${version}${current ? ' (current)' : ''}${score ? `, with ${score} on the held-out sets` : ''}`, await versions.innerText());
  }

  await signIn(page, ENGINEER);
  const income = await ask(page, 'Lease income for June 2025');
  figure(income, '1,461.25');

  await signIn(page, 'knowledge_engineer.meridian@example.com');
  const beforeRollback = await header(page);
  await view(page, 'onboard');
  const again = page.locator('#ob-versions tr', { hasText: '1.8.3' }).getByRole('button', { name: 'Release again', exact: true }).last();
  await waitForOnboardJob(page, await onboardPress(page, again, '/onboard/run', null, 'Release again'), 'release', 'done');
  await headerChanged(page, beforeRollback);

  await signIn(page, ENGINEER);
  const reverted = await ask(page, 'Lease income for June 2025');
  check(/^abstain/.test(reverted.behaviour), 'after Release again on 1.8.3, "Lease income for June 2025" abstains again', reverted);
  const rentals = await ask(page, 'Lease rentals for June 2025');
  figure(rentals, '1,461.25');
}

// Step 14 in two halves, which the walkthrough's parts may run apart (HALVES): the OSI YAML unit, its update and its
// rollback; then, with the API stopped and the unit reset, the Markdown form. In a row the one follows the other.
async function semanticBusinessUnit() {
  await semanticOsi();
  await semanticMarkdown();
}

async function semanticOsi() {
  kge('source', 'UNIT=bancassurance', 'LABEL=Bancassurance', 'SEMANTIC=examples/bancassurance-osi', 'PRINCIPAL=knowledge_engineer.meridian@example.com');
  const drafted = kge('draft', 'UNIT=bancassurance', 'PRINCIPAL=knowledge_engineer.meridian@example.com');
  check(drafted.includes('drafted'), 'the OSI YAML model drafts the unit', drafted);
  const recipeDraft = fs.readFileSync(path.join(DEMO, 'clients/meridian/units/bancassurance/draft.yaml'), 'utf8');
  check(recipeDraft.includes("figure: '1200.00'") && recipeDraft.includes("figure: '2000.00'"),
    'the filtered and month-end golden figures are 1,200.00 and 2,000.00', recipeDraft);
  check(recipeDraft.includes('id: BR-01') && recipeDraft.includes('id: BR-02') && !recipeDraft.includes('id: BR-03'),
    'the two matching client figures are drafted and the mismatch is held', recipeDraft);
  const status = kge('onboard-status');
  check(status.includes("Your figure for 'Board-reported active-policy written premium for June 2025' is 1,250.00; your SQL returns 1,200.00"),
    'the deliberate mismatch is an open request: 1,250.00 stated, 1,200.00 returned', status);
  kge('accept', 'UNIT=bancassurance', 'ITEM=all', 'PRINCIPAL=business_team.meridian@example.com');
  kge('certify-draft', 'UNIT=bancassurance', 'ITEM=all', 'PRINCIPAL=steward_glossary.meridian@example.com');
  const onboarded = kge('onboard', 'REPEATS=1');
  const hash = (onboarded.match(/onboard: candidate ([0-9a-f]{64})/) || [])[1];
  check(hash && onboarded.includes('onboard: gate passed'), 'the semantic candidate passes its post-load checks', onboarded.slice(-3000));
  kge('sign-off', `HASH=${hash}`, 'ROLE=steward_glossary');
  kge('release', `HASH=${hash}`);
  const answer = kge('agent', 'PRINCIPAL=analyst_enterprise.meridian@example.com', 'AGENT_ARM=treatment', 'Q=Gross written premium for June 2025');
  check(answer.includes('figure 1,200 from premium.premium_amount'),
    'Gross written premium for June 2025: figure 1,200 from premium.premium_amount', answer);
  const inForce = kge('agent', 'PRINCIPAL=analyst_enterprise.meridian@example.com', 'AGENT_ARM=treatment', 'Q=In force premium for June 2025');
  check(inForce.includes('figure 2,000 from premium_snapshot.in_force_premium'),
    'In force premium for June 2025: 2,000 at the latest June month end, not 3,900 over both snapshots', inForce);
  const g042 = kge('agent', 'PRINCIPAL=analyst_enterprise.meridian@example.com', 'AGENT_ARM=treatment', 'Q=Total bank revenue in GBP for Q2 2025');
  check(g042.includes('abstain') && g042.includes('No GBP conversion standard exists'),
    'the GBP unit moves no other answer: Total bank revenue in GBP for Q2 2025 still abstains', g042);
  await state.page.reload();
  await signIn(state.page, 'business_team.meridian@example.com');
  const card = state.page.locator('.unit-card').filter({hasText: 'Bancassurance'});
  await card.first().waitFor();   // the cards render after sign-in; count() alone does not wait for them
  check((await card.count()) === 1 && (await card.innerText()).includes('bancassurance v1:'),
    'the Bancassurance card shows its one-line status', await card.innerText());
  check((await card.innerText()).includes('2 from client · 2 drafted'),
    'the Bancassurance card splits client and drafted golden questions', await card.innerText());
  const opened = state.context.waitForEvent('page');
  await state.page.locator('#ob-guide').click();
  const guide = await opened;
  await guide.waitForLoadState();
  check(await guide.getByRole('heading', { name: 'Business team' }).isVisible(), 'the onboarding guide link opens the business guide');
  await guide.close();

  // Onboarding is continuous: the live unit is updated by the same command with a second folder. The update is drafted
  // beside it and compared item by item; only what changed is reviewed; build lands it and the same gates release it.
  kge('source', 'UNIT=bancassurance', 'LABEL=Bancassurance', 'SEMANTIC=examples/bancassurance-osi-v2', 'PRINCIPAL=knowledge_engineer.meridian@example.com');
  kge('draft', 'UNIT=bancassurance', 'PRINCIPAL=knowledge_engineer.meridian@example.com');
  const pending = kge('onboard-status');
  check(pending.includes('bancassurance v2 (update): 4 changed, 3 added, 4 removed — awaiting acceptance; v1 stays live'),
    'the update is compared with the live unit: 4 changed, 3 added, 4 removed, awaiting acceptance, v1 live', pending);
  check(pending.includes('added ontology-commission-fibo-monetary-amount') && pending.includes('removed ontology-in_force_premium-fibo-monetary-amount'),
    'the new term and the removed one each bring their candidate mapping to an industry standard', pending);
  check(pending.includes('changed BANCASSURANCE-D01: expected figure 1200.00 -> 1650.00'),
    'the drafted golden figure moves from 1,200.00 to 1,650.00', pending);
  check(pending.includes("recipe policy.policy_id = premium.policy_id AND policy.status = 'active' -> " +
    "policy.policy_id = premium.policy_id AND policy.status IN ('active', 'lapsed')") &&
    pending.includes('table premium: column commission_amount added') && pending.includes('added commission: new term: Commission'),
    'what changed lists the widened recipe, the new column and the new measure', pending);
  check(pending.includes('removed in_force_premium: removed term: In Force Premium') &&
    pending.includes("Released golden question BR-01 ('In force premium at 30 June 2025') depends on in_force_premium"),
    'the removed metric is a proposed removal, and the released golden questions resting on it open requests', pending);
  const updateDraft = fs.readFileSync(path.join(DEMO, 'clients/meridian/units/bancassurance/update/draft.yaml'), 'utf8');
  check(updateDraft.includes('title: Commission for June 2025') && updateDraft.includes("figure: '245.05'"),
    'Commission for June 2025 is drafted new at 245.05', updateDraft);
  await state.page.reload();
  await signIn(state.page, 'business_team.meridian@example.com');
  const updating = state.page.locator('.unit-card').filter({hasText: 'Bancassurance'});
  await updating.first().waitFor();
  check((await updating.innerText()).includes('bancassurance v2 (update): 4 changed, 3 added, 4 removed') &&
    (await updating.innerText()).includes('What changed in v2'),
    'the Bancassurance card shows the update and its what-changed list', await updating.innerText());
  const stillV1 = kge('agent', 'PRINCIPAL=analyst_enterprise.meridian@example.com', 'AGENT_ARM=treatment', 'Q=Gross written premium for June 2025');
  check(stillV1.includes('figure 1,200 from premium.premium_amount'), 'while v2 is reviewed, nothing live changes: v1 answers 1,200', stillV1);
  kge('accept', 'UNIT=bancassurance', 'ITEM=all', 'PRINCIPAL=business_team.meridian@example.com');
  kge('certify-draft', 'UNIT=bancassurance', 'ITEM=all', 'PRINCIPAL=steward_glossary.meridian@example.com');
  const updatedRun = kge('onboard', 'REPEATS=1');
  const hash2 = (updatedRun.match(/onboard: candidate ([0-9a-f]{64})/) || [])[1];
  check(hash2 && hash2 !== hash && updatedRun.includes('bancassurance v2 landed (4 changed, 3 added, 4 removed)') &&
    updatedRun.includes('onboard: gate passed'), 'onboarding lands v2 and its candidate passes the same checks', updatedRun.slice(-3000));
  // v2 landed in a warehouse of its own: until its release, a fresh process answers v1's definitions on v1's rows. v2's
  // second 30 June snapshot would make v1's in-force figure 3,950 if it read v2's rows.
  const landedGwp = kge('agent', 'PRINCIPAL=analyst_enterprise.meridian@example.com', 'AGENT_ARM=treatment', 'Q=Gross written premium for June 2025');
  check(landedGwp.includes('figure 1,200 from premium.premium_amount'),
    'v2 landed but not released: Gross written premium for June 2025 still answers 1,200', landedGwp);
  const landedInForce = kge('agent', 'PRINCIPAL=analyst_enterprise.meridian@example.com', 'AGENT_ARM=treatment', 'Q=In force premium for June 2025');
  check(landedInForce.includes('figure 2,000 from premium_snapshot.in_force_premium'),
    'v2 landed but not released: In force premium for June 2025 still 2,000, from v1\'s rows, not 3,950 from v2\'s', landedInForce);
  kge('sign-off', `HASH=${hash2}`, 'ROLE=steward_glossary');
  kge('release', `HASH=${hash2}`);
  const widened = kge('agent', 'PRINCIPAL=analyst_enterprise.meridian@example.com', 'AGENT_ARM=treatment', 'Q=Gross written premium for June 2025');
  check(widened.includes('figure 1,650 from premium.premium_amount'),
    'after v2 is released, Gross written premium for June 2025 answers 1,650 (active and lapsed)', widened);
  const commission = kge('agent', 'PRINCIPAL=analyst_enterprise.meridian@example.com', 'AGENT_ARM=treatment', 'Q=Commission for June 2025');
  check(commission.includes('figure 245.05 from premium.commission_amount'), 'Commission for June 2025 answers 245.05', commission);
  const released = kge('onboard-status');
  check(released.includes(`bancassurance v2: 9/9 accepted, 9/9 certified, released in ${hash2.slice(0, 12)}`),
    'the status line says v2 is released', released);
  // The rollback: the first candidate's hash names v1's warehouse, so v1's definitions answer on v1's rows again
  kge('release', `HASH=${hash}`);
  const rolledGwp = kge('agent', 'PRINCIPAL=analyst_enterprise.meridian@example.com', 'AGENT_ARM=treatment', 'Q=Gross written premium for June 2025');
  check(rolledGwp.includes('figure 1,200 from premium.premium_amount'),
    'after the rollback, Gross written premium for June 2025 answers 1,200 again', rolledGwp);
  const rolledInForce = kge('agent', 'PRINCIPAL=analyst_enterprise.meridian@example.com', 'AGENT_ARM=treatment', 'Q=In force premium for June 2025');
  check(rolledInForce.includes('figure 2,000 from premium_snapshot.in_force_premium'),
    'after the rollback, In force premium for June 2025 is 2,000 again, v1\'s definitions on v1\'s rows', rolledInForce);
  // The reset reloads the graph the API holds open: stop the API first, as the README's step 14 does
  await stop(state.meridian);
  kge('reset-onboard', 'UNIT=bancassurance');
}

async function semanticMarkdown() {
  // The Markdown form goes through the drafting flow: on the labelled stand-in, whose one refused recipe is corrected
  // on retry, then with no model, where rules read only the documented table and the prose becomes open requests.
  const markdown = ['UNIT=bancassurance', 'LABEL=Bancassurance', 'SEMANTIC=examples/bancassurance-markdown', 'PRINCIPAL=knowledge_engineer.meridian@example.com'];
  const unitDir = path.join(DEMO, 'clients/meridian/units/bancassurance');
  run('kge', ['source', ...markdown], { MODEL_PROVIDER: 'mock', MODEL_HIGH_PROVIDER: 'mock', MODEL_MEDIUM_PROVIDER: 'mock', MODEL_LOW_PROVIDER: 'mock' });
  run('kge', ['draft', 'UNIT=bancassurance', 'PRINCIPAL=knowledge_engineer.meridian@example.com'], { MODEL_PROVIDER: 'mock', MODEL_HIGH_PROVIDER: 'mock', MODEL_MEDIUM_PROVIDER: 'mock', MODEL_LOW_PROVIDER: 'mock' });
  const history = fs.readFileSync(path.join(unitDir, 'history.jsonl'), 'utf8').split('\n').filter(Boolean).map((line) => JSON.parse(line));
  const recipes = history.find((entry) => entry.step === 'draft-recipes');
  check(recipes && recipes.detail.made_by === 'model' && recipes.detail.tries === 2,
    'the stand-in\'s refused recipe is corrected on retry: draft-recipes, tries 2', JSON.stringify(recipes));
  const modelDraft = fs.readFileSync(path.join(unitDir, 'draft.yaml'), 'utf8');
  check((modelDraft.match(/made_by: model/g) || []).length === 4 && modelDraft.includes('model: mock:mock') &&
    modelDraft.includes('title: Gross written premium for June 2025') && modelDraft.includes("figure: '2000.50'") &&
    modelDraft.includes('id: ontology-written_premium-fibo-monetary-amount'),
    'the source, the term, Gross written premium for June 2025 (2,000.50) and the term\'s mapping are made_by: model', modelDraft);
  const standardsStep = history.find((entry) => entry.step === 'draft-standards');
  check(standardsStep && standardsStep.detail.made_by === 'model' && standardsStep.detail.tries === 2 &&
    standardsStep.detail.reason.includes('is not one of the platform\'s preloaded concepts'),
    'the stand-in\'s IRI the platform does not preload is refused and corrected on retry: draft-standards, tries 2', JSON.stringify(standardsStep));
  kge('reset-onboard', 'UNIT=bancassurance');
  run('kge', ['source', ...markdown], { MODEL_PROVIDER: 'none' });
  run('kge', ['draft', 'UNIT=bancassurance', 'PRINCIPAL=knowledge_engineer.meridian@example.com'], { MODEL_PROVIDER: 'none' });
  const rulesDraft = fs.readFileSync(path.join(unitDir, 'draft.yaml'), 'utf8');
  check((rulesDraft.match(/made_by: rules/g) || []).length === 1 && !rulesDraft.includes('made_by: model'),
    'with no model, rules draft only the source', rulesDraft);
  const requests = kge('onboard-status');
  check(requests.includes('Restate the prose in semantic.md') && requests.includes('Define written_premium as plain conditions'),
    'the skipped prose and the prose recipe are open requests', requests);
  kge('reset-onboard', 'UNIT=bancassurance');
}

// Industry standards and data policies (#57): Meridian's NNA and AUM are mapped to the platform's preloaded standards;
// a new unit's terms are drafted mappings to them, and its personal column a candidate policy.
const NNA_MAP = 'What is NNA?';
async function industryStandards() {
  kge('source', 'UNIT=bancassurance', 'LABEL=Bancassurance', 'SEMANTIC=examples/bancassurance-osi', 'PRINCIPAL=knowledge_engineer.meridian@example.com');
  kge('draft', 'UNIT=bancassurance', 'PRINCIPAL=knowledge_engineer.meridian@example.com');
  const drafted = fs.readFileSync(path.join(DEMO, 'clients/meridian/units/bancassurance/draft.yaml'), 'utf8');
  check(drafted.includes('id: ontology-written_premium-fibo-monetary-amount') && drafted.includes('id: ontology-in_force_premium-fibo-monetary-amount')
    && drafted.includes('relation: broadMatch') && drafted.includes('structural: a figure in GBP is an amount of money'),
    'each term is drafted a broadMatch mapping to FIBO\'s monetary amount: a figure in GBP is an amount of money', drafted);
  check(drafted.includes('id: policy-policyholder-name') && drafted.includes('column: bancassurance.policyholder.name') &&
    drafted.includes('iri: https://w3id.org/dpv#PersonalData') && (drafted.match(/kind: policy/g) || []).length === 1,
    'the policyholder\'s name, and no key, status, date or amount, is a candidate policy mapped to DPV\'s personal data', drafted);
  const asked = kge('onboard-status');
  check(asked.includes("Confirm there's no industry equivalent for Written Premium, or name the nearest.") &&
    asked.includes("Confirm there's no industry equivalent for In Force Premium, or name the nearest."),
    'no preloaded concept matches a premium by name: the steward is asked to confirm, or name the nearest', asked);
  kge('accept', 'UNIT=bancassurance', 'ITEM=all', 'PRINCIPAL=business_team.meridian@example.com');
  kge('certify-draft', 'UNIT=bancassurance', 'ITEM=all', 'PRINCIPAL=steward_glossary.meridian@example.com');
  const closed = kge('onboard-status');
  check(!closed.includes("Confirm there's no industry equivalent"), 'certifying each term\'s mapping closes both requests', closed);
  state.meridian = await serve(['serve', 'DEMO_MODE=1', `PORT=${PORT}`], PORT);
  await state.page.close();
  const page = state.page = await open(state.context, PORT);
  await signIn(page, 'business_team.meridian@example.com');
  const card = page.locator('.unit-card').filter({ hasText: 'Bancassurance' });
  await card.first().waitFor();
  const rows = await card.first().locator('table.progress tr').evaluateAll((r) => r.slice(1).map((x) => [...x.cells].map((c) => c.textContent.trim())));
  const row = (name) => (rows.find((r) => r[0] === name) || []).slice(1).join('/');
  check(row('Industry ontology') === '2/2/2' && row('Governance') === '1/1/1',
    'the card\'s progress by sub-graph: two industry-ontology items and one governance item, accepted and certified', rows);
  await signIn(page, 'analyst_enterprise.meridian@example.com');
  check(await armChoice(page) === null, 'as analyst_enterprise, no arm is offered: the default answers');
  await signIn(page, ENGINEER);
  await view(page, 'ask');
  await pickArm(page, 'graph');
  const nna = await ask(page, NNA_MAP);
  check(nna.behaviour === 'cite_certified' && nna.text.includes('MD-NET-NEW-ASSETS'), `"${NNA_MAP}": the certified NNA definition, as step 2 gives it`, nna.text);
  const nnaMap = await tab(page, 'map');
  check(/industry standards/i.test(nnaMap) && nnaMap.includes('cash flow') && nnaMap.includes('monetary amount') &&
    nnaMap.includes('MoneyTransfer') && nnaMap.includes('relatedMatch') && nnaMap.includes('master_2026Q2') &&
    nnaMap.includes('Financial Industry Business Ontology (FIBO)') && nnaMap.includes('30.1 (2026-09-16)') &&
    nnaMap.includes('https://spec.edmcouncil.org/fibo/ontology/FND/Accounting/CashFlows/CashFlow'),
    'the Map tab lists NNA\'s industry standards: cash flow and monetary amount (broadMatch, FIBO), MoneyTransfer (relatedMatch, schema.org)', nnaMap);
  check(!(await page.locator('#tab-map a[href*="edmcouncil"]').count()), 'each IRI is plain text, not a link');
  const w16 = await ask(page, W16);
  figure(w16, '7,641,422.24', `"${W16}", as step 6 gives it`);
  const aumMap = await tab(page, 'map');
  check(/industry standards/i.test(aumMap) && aumMap.includes('market value') && aumMap.includes('holding') &&
    aumMap.includes('monetary amount'), 'the Map tab lists AUM\'s: market value and monetary amount (broadMatch), holding (relatedMatch)', aumMap);
  await stop(state.meridian);
  kge('reset-onboard', 'UNIT=bancassurance');
}

const STEPS = [
  ['Build and serve', buildAndServe],
  ['The Wealth questions', wealthQuestions],
  ['Retail and Wealth, Option B', optionB],
  ['A pack edit through the onboarding gate (steps 4 to 8)', packEdit],
  ['A failed check leaves a candidate', failedCheck],
  ['AUM, added later by a pack edit alone', aum],
  ['The overlay survives a rebuild', overlay],
  ['Two profiles side by side', twoProfiles],
  ['A new client, onboarded from its pack alone', newClient],
  ['A new business unit, from a DDL file and its data, on the page', ddlBusinessUnit],
  ['Point at an invented database (a new client)', inventedDatabaseClient],
  ['Rich answers, a page switch', richAnswers],
  ['The improvement job', improveJob],
  ['A new business unit, from semantic files, documents and client figures', semanticBusinessUnit],
  ['Industry standards and data policies', industryStandards],
];

// The walkthrough dealt into parts, each run alone from a clean build (PART=i/N; make e2e-full runs them in a row): every
// step, each half of step 14 (14a, 14b), Cerebro joined to KGE and the discovery portal alone in exactly one part. Steps 10 to 13 stay together
// (12 and 13 ask what 10 onboards); each part takes its steps in the README's order. Without PART the whole walkthrough
// runs, in a row.
const HALVES = { 14: [['14a', semanticOsi], ['14b', semanticMarkdown]] };
const PARTS = [
  [1, 2, 3, 4, 5, 'cerebro', 'portal'],
  [6, 7, 8, 9, '14b', 15],
  [10, 11, 12, 13],
  ['14a'],
];
// The smoke part (PART=smoke, the full check's one e2e leg, e2e-smoke; owner, 2026-11-16): steps 1 and 2 as the whole
// walkthrough runs them, which build and serve Meridian, sign in, ask the golden questions, read the labelled answers
// and open Context. The four parts above run on the nightly job (make e2e-full).
const SMOKE = [1, 2];
const PART = process.env.PART || '';
const PIECES = [...STEPS.flatMap((_, i) => (HALVES[i + 1] || [[i + 1]]).map(([id]) => id)), 'cerebro', 'portal'];

// A part that does not start at step 1, or that skips the piece before one of its own, starts as that piece would find
// the demo in a row: Meridian served on PORT with its page open (what step 1 leaves), or, before step 14's second half
// and step 15, stopped (what the first half leaves). It checks nothing, so the parts' checks add up to the whole's.
const STOPPED_BEFORE = new Set(['14b', 15]);
async function arrive(id) {
  if (STOPPED_BEFORE.has(id)) {
    if (state.meridian) { await stop(state.meridian); state.meridian = null; }
    if (!state.page) state.page = await state.context.newPage();
    return;
  }
  if (state.meridian && !state.meridian.exited) return;
  const journal = path.join(DEMO, profile('meridian').store, 'overlay', 'decisions.jsonl');
  if (fs.existsSync(journal) && fs.readFileSync(journal, 'utf8').trim() !== '')
    throw new Failure(`not a fresh steward queue (${journal}): kge reset-overlay graph pipeline, with the API stopped`);
  if (fs.readFileSync(PACK, 'utf8').includes(ALIAS)) throw new Failure('the pack is not as committed: a takings alias is in it');
  say('(this part starts as step 1 leaves the demo: Meridian served, its page open)');
  state.meridian = await serve(['demo', 'DEMO_MODE=1', `PORT=${PORT}`], PORT);
  state.oldHash = profile('meridian').current;
  if (state.page) await state.page.close();
  state.page = await open(state.context, PORT);
}

// The part PART names, as its pieces (steps' numbers, step 14's halves, the portal); every piece, in a row, without it. A
// PART that is not i/N for the N parts above is refused before anything runs.
function chosenPart() {
  const all = PIECES;
  const dealt = PARTS.flat();
  if (dealt.length !== all.length || !all.every((s) => dealt.includes(s)))
    throw new Error(`PARTS deals ${JSON.stringify(dealt)}, not every step, Cerebro and the portal once`);
  if (!PART) return { label: '', steps: new Set(all) };
  if (PART === 'smoke') return { label: 'smoke', steps: new Set(SMOKE) };
  const m = /^(\d+)\/(\d+)$/.exec(PART);
  if (!m || Number(m[2]) !== PARTS.length || Number(m[1]) < 1 || Number(m[1]) > PARTS.length) {
    console.error(`kge demo-script: PART is i/${PARTS.length}, i from 1 to ${PARTS.length}, not '${PART}'`);
    process.exit(2);
  }
  return { label: PART, steps: new Set(PARTS[Number(m[1]) - 1]) };
}

// Wrapped text in a data asset's grid (#430 D): on retail.transaction's tab, a wrapped cell's line boxes sit at the body
// text's line spacing (one and a half times the font size, near enough), not a row apart, and a row with no wrapped cell stays 48px tall.
async function wrappedLines(page, base, name) {
  await page.goto(`${base}/productDetails/retail.transaction`);
  await page.locator('#DPDRoot h1').first().waitFor();
  await page.getByRole('tab').filter({ hasText: name }).first().click();
  await page.locator('.mktplce-grid .ag-center-cols-container .ag-row .ag-cell').first().waitFor();
  const seen = await page.evaluate(() => {
    const wrapped = []; const plain = [];
    for (const row of document.querySelectorAll('.mktplce-grid .ag-center-cols-container .ag-row')) {
      let lines = 1;
      for (const cell of row.querySelectorAll('.ag-cell')) {
        const rects = [];
        const walk = document.createTreeWalker(cell, NodeFilter.SHOW_TEXT);
        for (let n = walk.nextNode(); n; n = walk.nextNode()) {
          if (!n.textContent.trim()) continue;
          const range = document.createRange(); range.selectNodeContents(n); rects.push(...range.getClientRects());
        }
        const tops = [...new Set(rects.filter((r) => r.width > 0).map((r) => Math.round(r.top)))].sort((a, b) => a - b);
        if (tops.length > 1) {
          lines = tops.length;
          wrapped.push({ text: cell.textContent.slice(0, 30), gap: tops[1] - tops[0], font: parseFloat(getComputedStyle(cell).fontSize), row: row.getBoundingClientRect().height });
        }
      }
      if (lines === 1) plain.push(row.getBoundingClientRect().height);
    }
    return { wrapped, plain: [...new Set(plain)] };
  });
  check(seen.wrapped.length > 0 && seen.wrapped.every((w) => w.gap >= w.font * 1.3 && w.gap <= w.font * 1.6 && w.gap < w.row / 2),
    `the ${name} tab: a wrapped cell's lines sit at the body text's spacing, not a row apart`, seen.wrapped.slice(0, 3));
  check(seen.plain.length > 0 && seen.plain.every((h) => h === 48), `the ${name} tab: a row with no wrapped cell stays 48px tall`, seen.plain);
}

// The discovery portal alone (issue #163): KGE_URL empty, its own catalogue file and its own people, run as Discover
// alone (#203: the Knowledge home, Certify and Context switched off). In dark and in light, as the system asks: the paper, the navy bar, the global bar names ALTA alone;
// then the viewer's choice, set before the page draws and kept across a reload.
async function portalAlone() {
  if (PORTAL_PORT) for (const server of [...SERVERS]) await stop(server);
  const people = fs.mkdtempSync(path.join(require('os').tmpdir(), 'kge-e2e-portal-'));
  fs.writeFileSync(path.join(people, 'principals.json'), JSON.stringify([{ principal: 'reader.portal@example.com', role: 'Reader', reads: ['retail'], processes: ['querying'] }]));
  run('node', ['portal/server/src/passwords.js', people]);
  const password = fs.readFileSync(path.join(people, 'passwords.txt'), 'utf8').trim().split(/\s+/)[1];
  const secret = fs.readFileSync(path.join(people, 'session_secret'), 'utf8').trim();
  state.portal = await serve(['portal', 'KGE_URL=', 'PORTAL_CATALOGUE_FILE=examples/meridian-portal/catalogue.yaml', `PORTAL_PORT=${PORT4}`], PORT4, HOST, {
    PORTAL_IDENTITIES_FILE: path.join(people, 'principals.json'), PORTAL_PASSWORDS_FILE: path.join(people, 'passwords.json'),
    PORTAL_SESSION_SECRET: secret, PORTAL_COOKIE_SECURE: 'false',
    PORTAL_KNOWLEDGE_HOME: 'off', PORTAL_APP_CERTIFY: 'off', PORTAL_APP_CONTEXT: 'off', PORTAL_APP_DISCOVER: 'on', PORTAL_APP_CEREBRO: 'off' });
  try {
    for (const mode of ['dark', 'light']) {
      const context = await state.browser.newContext({ locale: 'en-US', viewport: { width: 1400, height: 900 }, colorScheme: mode });
      await context.addInitScript(() => document.addEventListener('DOMContentLoaded', () => { window.THEME_AT_LOAD = document.documentElement.dataset.theme || 'system'; }));
      const page = await context.newPage();
      await page.goto(`http://${HOST}:${PORT4}/`);
      await page.getByRole('textbox', { name: 'Username' }).fill('reader.portal@example.com');
      await page.getByRole('textbox', { name: 'Password' }).fill(password);
      await page.getByRole('button').filter({ hasText: /Login|Sign in/ }).first().click();
      await page.waitForURL(/\/home/);
      // Every navigation re-reads who is signed in (RequiredAuth shows Loading meanwhile) and the bar draws without the
      // app's name until the settings are in, so the bar can be replaced between a wait and a read: each look is taken
      // in one pass of the page, once the bar is there with its name.
      await page.locator('header.gb-bar .gb-home[aria-label]').waitFor();
      const seen = async () => (await page.waitForFunction(() => {
        const bar = document.querySelector('header.gb-bar');
        if (!bar || !bar.querySelector('.gb-home[aria-label]')) return null;
        return {
          paper: getComputedStyle(document.body).backgroundColor,
          bar: getComputedStyle(bar).backgroundColor,
          scheme: getComputedStyle(document.documentElement).colorScheme,
          chosen: document.documentElement.dataset.theme || 'system',
          atLoad: window.THEME_AT_LOAD,
          stored: (() => { try { return localStorage.getItem('v3-theme'); } catch (e) { return 'unreadable'; } })(),
          appNames: [...document.querySelectorAll('header.gb-bar .gb-applink')].map((el) => el.textContent.trim()),
          switchers: document.querySelectorAll('header.gb-bar button[aria-label^="Switch app"]').length,
          askLinks: [...document.querySelectorAll('header.gb-bar a, nav[aria-label="Discover"] a')].filter((a) => a.textContent.trim() === 'Ask').length,
        };
      })).jsonValue();
      let now = await seen();
      check(now.paper === PAPER[mode] && now.bar === BAR && now.scheme === mode && now.chosen === 'system' && now.stored === null,
        `the portal alone in ${mode} mode, as the system asks: its paper, the navy bar`, now);
      check(JSON.stringify(now.appNames) === '["ALTA"]' && now.switchers === 0,
        'the portal alone: its global bar names ALTA, with no app switcher', now);
      if (mode === 'dark') {
        // Ask ALTA stays in the one-row bar on Home, Explore and a data asset's page. In single-app mode (#203),
        // the global bar names ALTA without a switcher, and there is no Ask link to KGE.
        const ask = page.locator('header.gb-bar button.v3-btn-ai');
        check(await ask.count() === 1 && flat(await ask.textContent()) === 'Ask ALTA', 'the portal alone: the Ask ALTA button in its bar on its home page', await ask.count());
        await ask.click();
        await page.locator('.show-chatbot aside.chatbot').waitFor();
        check(await ask.getAttribute('aria-expanded') === 'true', 'and it opens the Ask panel');
        await page.goto(`http://${HOST}:${PORT4}/search`);
        const cards = page.getByRole('button', { name: 'Cards', exact: true });
        await cards.waitFor();
        check(await cards.getAttribute('aria-pressed') === 'true', 'Explore defaults to Cards');
        await page.getByRole('button', { name: 'Table', exact: true }).click();
        const row = page.locator('main.cx-explore [id^="cx-row-"]').first();
        await row.waitFor();
        const label = await ask.getAttribute('aria-label');
        check(await ask.count() === 1 && /^Ask ALTA about /.test(label || ''), `on Explore, Ask is scoped to the data assets in view: ${label}`, label);
        const id = (await row.getAttribute('id')).slice('cx-row-'.length);
        await page.goto(`http://${HOST}:${PORT4}/productDetails/${encodeURIComponent(id)}`);
        await page.locator('#DPDRoot h1').first().waitFor();
        const scoped = await ask.getAttribute('aria-label');
        check(await ask.count() === 1 && /^Ask ALTA about /.test(scoped || ''), `on a data asset's page, Ask is scoped to it: ${scoped}`, scoped);
        await page.getByRole('tab', { name: 'Lineage', exact: true }).click();
        await page.locator('.react-flow__node').first().waitFor({ timeout: 20000 });
        const lineageNodes = await page.locator('.react-flow__node').count();
        check(lineageNodes > 0, 'the asset Lineage tab renders React Flow nodes', lineageNodes);
        for (const name of ['Fields', 'Field Data Quality']) await wrappedLines(page, `http://${HOST}:${PORT4}`, name);
        now = await seen();
        check(JSON.stringify(now.appNames) === '["ALTA"]' && now.switchers === 0 && now.askLinks === 0,
          'and ALTA alone in the global bar, with no switcher or Ask link to KGE', now);
        await page.goto(`http://${HOST}:${PORT4}/home`);
        await page.locator('header.gb-bar .gb-home[aria-label]').waitFor();
      }
      const other = mode === 'dark' ? 'light' : 'dark';
      await page.locator('header.gb-bar button.v3-theme').click();
      if (mode === 'light') await page.locator('header.gb-bar button.v3-theme').click();
      now = await seen();
      check(now.chosen === other && now.stored === other && now.paper === PAPER[other] && now.scheme === other,
        `the portal: the viewer chooses ${other}, remembered as v3-theme=${other}`, now);
      await page.reload();
      await page.locator('header.gb-bar .gb-home[aria-label]').waitFor();
      now = await seen();
      check(now.atLoad === other && now.chosen === other && now.stored === other && now.paper === PAPER[other] && now.bar === BAR,
        `the portal after a reload: ${other} already set before the page drew, and kept`, now);
      await context.close();
    }
  } finally {
    await stop(state.portal);
    state.portal = null;
    fs.rmSync(people, { recursive: true, force: true });
  }
}

// Cerebro joined to KGE (MAR-232, cerebro.md §2, §6, §7): Meridian served again with Cerebro the portal's one app and the mock
// agent (PORTAL_ASK_MODEL_PROVIDER=mock; KGE's MODEL_PROVIDER stays none), so no live model is called. A steward sees
// Curate and its View in graph opens Graph on the node KGE names. A business user has Chat only, including at a Graph
// or Curate address. A steward's modes keep one conversation and the selected node, and the address reopens
// the same mode and node, Graph draws Meridian's graph, and Ask about this fills the next question. Nothing is decided:
// the steward queue is left as it was found.
const STEWARD = 'steward_glossary.meridian@example.com';
const BUSINESS = 'analyst_enterprise.meridian@example.com';
async function cerebro() {
  if (state.meridian) { await stop(state.meridian); state.meridian = null; }
  state.meridian = await serve(['demo', 'DEMO_MODE=1', `PORT=${PORT}`], PORT, HOST,
    { PORTAL_APP_CONTEXT: 'off', PORTAL_APP_CEREBRO: 'on', PORTAL_ASK_MODEL_PROVIDER: 'mock', PORTAL_ASK_MODEL: 'mock-model' });
  const target = CONTEXT_SERVERS.get(`${HOST}:${PORT}`);
  const modeOf = (page) => new URL(page.url()).searchParams.get('mode');
  const nodeOf = (page) => new URL(page.url()).searchParams.get('node');
  const modes = (page) => page.locator('.cerebro-modes [role="tab"]').allInnerTexts();
  const as = async (who) => {
    const context = await state.browser.newContext({ locale: 'en-US', viewport: { width: 1400, height: 900 } });
    const page = await context.newPage();
    await page.route(`${target.api}/**`, (route) => { FORBIDDEN_REQUESTS.push(route.request().url()); route.abort(); });
    const signed = await page.request.post(`${target.portal}/session`, { data: { username: who, password: passwordFor(target, who) } });
    check(signed.ok(), `Cerebro: ${who} signs in to the portal`, signed.status());
    return { context, page };
  };
  const visit = async (page, address) => {
    await page.goto(`${target.portal}${address}`);
    await page.locator('main.cerebro-app .cerebro-modes [role="tab"]').first().waitFor({ timeout: ANSWER_MS });
  };
  const drawn = async (page) => {
    await page.locator('.cerebro-canvas .react-flow__node').first().waitFor({ timeout: ANSWER_MS });
    return page.locator('.cerebro-canvas .react-flow__node').count();
  };
  const tab = (page, name) => page.locator('.cerebro-modes [role="tab"]', { hasText: new RegExp(`^${name}$`) });
  const details = (page) => page.locator('.cerebro-details section[aria-label$=" details"]');
  const askBox = (page) => page.getByRole('textbox', { name: 'Ask' }).first();

  // (1) a business user: Chat only, including at a Graph or Curate address.
  {
    const { context, page } = await as(BUSINESS);
    try {
      await visit(page, '/cerebro');
      const seen = await modes(page);
      check(JSON.stringify(seen) === '["Chat"]', 'Cerebro, a business user: only the Chat tab', seen);
      for (const mode of ['graph', 'curate']) {
        await visit(page, `/cerebro?mode=${mode}`);
        await page.waitForFunction(() => new URL(location.href).searchParams.get('mode') === 'chat', null, { timeout: ANSWER_MS });
        check(modeOf(page) === 'chat' && await tab(page, 'Chat').getAttribute('aria-selected') === 'true'
          && await page.locator('.cerebro-canvas, [aria-label="Proposals"]').count() === 0,
        `a ${mode} address sends a business user to Chat with no graph or proposals shown`, page.url());
      }
      await goldenTableInPanel(page);
    } finally { await context.close(); }
  }

  // (4) #626: a golden-20 table answer opens whole in the side panel. The mock agent answers in text and calls no tool,
  // so the walkthrough asks KGE itself, as the business user, the golden-20 questions Cerebro offers (its Try one of
  // these), until one answers with a table, and the page's stream is handed that reply as the agent's ask call would
  // hand it, KGE's answer unchanged. The card shows Open with the table's size; Open shows every row of the table in the
  // panel beside the chat; Esc closes it.
  async function goldenTableInPanel(page) {
    const made = spawnSync(KGE, ['tokens', `PROFILE=${target.profile}`], { cwd: DEMO, env: env({}), encoding: 'utf8' });
    if (made.status !== 0) throw new Failure('could not prepare fixture identity tokens');
    const token = [...made.stdout.matchAll(/^(\S+@\S+)\s+(\S+)$/gm)].find((m) => m[1] === BUSINESS)?.[2];
    check(!!token, `Cerebro: a token for ${BUSINESS}, to ask KGE the golden 20`);
    const offered = await (await page.request.get(`${target.portal}/api/cerebro/questions`)).json();
    const questions = Array.isArray(offered?.questions) ? offered.questions : [];
    check(questions.length > 0, `Cerebro offers the golden-20 questions (${questions.length})`, offered);
    // Offline (MODEL_PROVIDER none) KGE builds no display block: Cerebro's card draws a grouped answer's table from its
    // rows (a group's name to its figure), as it does for any reply with group_by and rows (chatAnswer.js compactOf). The
    // first golden question whose answer has more than one grouped row is the one taken.
    let question = null, reply = null;
    const seen = [];
    for (const q of questions) {
      const asked = await fetch(`${target.api}/ask?display=1`, { method: 'POST', headers: { authorization: `Bearer ${token}`, 'content-type': 'application/json' }, body: JSON.stringify({ question: q }) });
      const body = asked.ok ? await asked.json() : null;
      const shown = body?.display && !body.display.error && Array.isArray(body.display.table?.rows) && body.display.table.rows.length > 0;
      const grouped = body && !body.error && body.group_by && body.rows && typeof body.rows === 'object' && Object.keys(body.rows).length > 1;
      seen.push([q, asked.status, body?.behaviour ?? null]);
      if (shown || grouped) { question = q; reply = body; break; }
    }
    check(!!reply, 'a golden-20 question answers with a table', seen);
    await page.route(`${target.portal}/api/cerebro/stream`, async (route) => {
      const messages = route.request().postDataJSON()?.input?.messages || [];
      const call = { type: 'ai', id: 'walkthrough-ai-1', content: '', tool_calls: [{ id: 'walkthrough-ask-1', name: 'ask', args: { question } }] };
      const result = { type: 'tool', id: 'walkthrough-tool-1', tool_call_id: 'walkthrough-ask-1', name: 'ask', content: JSON.stringify(reply) };
      const event = (name, data) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`;
      await route.fulfill({
        status: 200, headers: { 'content-type': 'text/event-stream', 'cache-control': 'no-store' },
        body: event('metadata', { run_id: 'walkthrough' }) + event('values', { messages: [...messages, call, result], trimmed: 0 }) + event('custom', { kind: 'outcome', outcome: 'answered', steps: 1 }),
      });
    });
    try {
      await visit(page, '/cerebro?mode=chat');
      await page.waitForFunction(() => new URL(location.href).searchParams.get('mode') === 'chat', null, { timeout: ANSWER_MS });
      await askBox(page).fill(question);
      await askBox(page).press('Enter');
      const card = page.locator('section.cerebro-conversation article[aria-label="Answer"]').first();
      await card.waitFor({ timeout: ANSWER_MS });
      const open = card.getByRole('button', { name: /^Open/ });
      const label = flat(await open.innerText());
      const size = /^Open · ([\d,]+) rows? × (\d+) columns?$/.exec(label);
      check(!!size, `Cerebro: the golden-20 table answer is a compact card with its size, "${label}"`, label);
      const rows = Number(size[1].replace(/,/g, '')), columns = Number(size[2]);
      check(await card.locator('tbody tr').count() === Math.min(3, rows), 'the card shows the table\'s first rows only', await card.locator('tbody tr').count());
      await open.click();
      const panel = page.locator('#cerebro-panel');
      await panel.waitFor({ timeout: ANSWER_MS });
      check(await panel.getByRole('tab', { name: 'Table', exact: true }).getAttribute('aria-selected') === 'true', 'Open shows the answer in the side panel, on its Table tab');
      const shownRows = await panel.locator('tbody tr').count();
      check(shownRows >= rows && await panel.locator('thead th').count() === columns,
        `the panel shows the table whole: ${rows} rows, ${columns} columns`, [shownRows, await panel.locator('thead th').count()]);
      check(await page.locator('section.cerebro-conversation').isVisible() && !(await panel.evaluate((el) => el.classList.contains('full'))),
        'the chat stays beside the panel');
      await page.keyboard.press('Escape');
      await panel.waitFor({ state: 'detached', timeout: ANSWER_MS });
      check(await page.locator('#cerebro-panel').count() === 0, 'Esc closes the panel');
    } finally { await page.unroute(`${target.portal}/api/cerebro/stream`); }
  }

  // (1)-(3) a steward.
  const { context, page } = await as(STEWARD);
  try {
    await visit(page, '/cerebro?mode=graph');
    const seen = await modes(page);
    check(JSON.stringify(seen) === '["Chat","Graph","Curate"]', 'Cerebro, a steward: Chat, Graph and Curate', seen);
    // (3) Graph draws Meridian's graph; a node clicked is selected and written to the address.
    const count = await drawn(page);
    // A node's id is the graph read's (react-flow's data-id); zoomed out, a node is drawn as a mark without its name.
    const ids = await page.locator('.cerebro-canvas .react-flow__node').evaluateAll((els) => els.map((el) => el.dataset.id));
    const nna = ids.find((id) => /^term:.*net new assets/i.test(id || ''));
    check(count > 0 && !!nna, `Graph draws Meridian's graph (${count} nodes on screen, the term Net New Assets among them)`, ids.slice(0, 20));
    await page.locator(`.cerebro-canvas .react-flow__node[data-id="${nna}"]`).click({ force: true });
    await details(page).first().waitFor();
    await page.waitForFunction(() => !!new URL(location.href).searchParams.get('node'));
    const node = nodeOf(page);
    check(node === nna && /Net New Assets/i.test(await details(page).first().innerText()), `a node clicked is selected, its details shown and the address names it: ${node}`, node);

    // (2) a question in Chat, then Chat -> Graph -> Curate -> Chat keeps the conversation and the node.
    await tab(page, 'Chat').click();
    await page.waitForFunction(() => new URL(location.href).searchParams.get('mode') === 'chat');
    const question = 'What is Net New Assets?';
    await askBox(page).fill(question);
    await askBox(page).press('Enter');
    const conversation = page.locator('section.cerebro-conversation');
    // Asked without a node, the mock model replies in text and calls no tool (it explores only an Ask about this node),
    // so no `ask` answer card is drawn: its reply is the answer here.
    await conversation.locator('.agentchat-ai .agentchat-answer', { hasText: "This is the mock model's answer." }).first().waitFor({ timeout: ANSWER_MS });
    check((await conversation.innerText()).includes(question), 'Chat: the mock agent answers the question in the conversation');
    for (const mode of ['Graph', 'Curate', 'Chat']) {
      await tab(page, mode).click();
      await page.waitForFunction((m) => new URL(location.href).searchParams.get('mode') === m, mode.toLowerCase());
      check(nodeOf(page) === node, `${mode}: the selected node is kept in the address`, page.url());
      if (mode === 'Graph') {
        await details(page).first().waitFor();
        check(/Net New Assets/i.test(await details(page).first().innerText()), 'Graph: the node is still selected, its details shown');
        const dock = page.locator('aside.cerebro-dock');
        check(await dock.count() === 1 && (await dock.innerText()).includes(question), "Graph: the docked chat shows the same conversation");
      }
      if (mode === 'Curate') await page.locator('[aria-label="Proposals"]').waitFor();
    }
    check((await page.locator('section.cerebro-conversation').innerText()).includes(question), 'back in Chat: the conversation is the same one');
    // The address reopens the same mode and node.
    await visit(page, `/cerebro?mode=graph&node=${encodeURIComponent(node)}`);
    await details(page).first().waitFor({ timeout: ANSWER_MS });
    check(modeOf(page) === 'graph' && nodeOf(page) === node && /Net New Assets/i.test(await details(page).first().innerText()),
      'the address reopens Graph on the same node', page.url());

    // (3) Ask about this fills the next question with the node.
    await page.getByRole('button', { name: 'Ask about this', exact: true }).click();
    await page.waitForFunction(() => new URL(location.href).searchParams.get('mode') === 'chat');
    // The question box is filled once Chat has drawn it with the node; read it when it is filled, or after ANSWER_MS.
    const until = Date.now() + ANSWER_MS;
    while (!(await askBox(page).inputValue()) && Date.now() < until) await sleep(250);
    const filled = await askBox(page).inputValue();
    check(filled.startsWith('About the term ') && /Net New Assets/i.test(filled), `Ask about this fills the question: "${filled}"`, filled);

    // (1) Curate for the steward: proposals; View in graph opens Graph on the node KGE names for the row.
    await visit(page, '/cerebro?mode=curate');
    await page.locator('[aria-label="Proposals"]').waitFor({ timeout: ANSWER_MS });
    const view = page.getByRole('button', { name: 'View in graph', exact: true });
    const kinds = curateChips(page);
    // The Proposals section is drawn while the queue loads; its kind chips only once it has loaded. All comes first.
    await kinds.first().waitFor({ timeout: ANSWER_MS });
    for (let i = 0; i < await kinds.count() && !(await view.count()); i += 1) {
      await kinds.nth(i).click();
      await page.waitForFunction((n) => document.querySelectorAll('section.curate-proposals [aria-label="Filter by kind"] button')[n]?.getAttribute('aria-pressed') === 'true', i);
    }
    check(await view.count() > 0, 'Curate, a steward: proposals, at least one with View in graph');
    await view.first().click();
    await page.waitForFunction(() => new URL(location.href).searchParams.get('mode') === 'graph');
    const opened = nodeOf(page);
    check(!!opened && /^[a-z_]+:/.test(opened), `View in graph opens Graph on the node KGE names: ${opened}`, page.url());
  } finally { await context.close(); }
}

// Whatever happens, the pack is put back, the old hash released, the servers stopped.
async function cleanUp() {
  if (state.pack !== null) { fs.writeFileSync(PACK, state.pack); console.log('   (the pack put back as it was)'); }
  for (const s of [...SERVERS]) await stop(s);
  if (state.onboarding) {
    try { kge('reset-onboard', 'UNIT=bancassurance', 'FORCE=1'); } catch (e) { console.log(`   Bancassurance reset failed: ${e.message}`); }
    try { kge('reset-onboard', 'UNIT=leasing', 'FORCE=1'); console.log('   (the DDL onboarding step reset)'); }
    catch (e) { console.log(`   DDL onboarding reset failed: ${e.message}`); }
    state.onboarding = null;
  }
  try { kge('reset-onboard', 'UNIT=bancassurance', 'FORCE=1'); } catch (_) { /* already reset above, or absent */ }
  if (state.newClient) {
    try { kge('reset-client', 'CLIENT=brackenridge'); } catch (e) { console.log(`   Brackenridge reset failed: ${e.message}`); }
    state.newClient = false;
  }
  if (state.released && state.oldHash) {
    try { kge('release', `HASH=${state.oldHash}`); } catch (e) { console.log(`   kge release HASH=${state.oldHash} failed: ${e.message}`); }
  }
  if (state.decided) console.log('   The steward decision of the overlay step is journaled: kge reset-overlay graph pipeline sets it aside.');
  if (state.browser) await state.browser.close();
}

async function main() {
  process.chdir(DEMO);
  const part = chosenPart();
  fs.rmSync(OUT, { recursive: true, force: true });   // this run's logs and screenshots, none of an earlier run's
  console.log(`The README's Demo script${part.label ? `, part ${part.label} (steps ${[...part.steps].join(', ')})` : ''}, driven in Chromium: Meridian on ${HOST}:${PORT}, Thornbury on ${HOST2}:${PORT2}, Fellmoor on ${HOST}:${PORT3}.`);
  let n = 0;
  let ran = 0;
  try {
    run('npm', ['ci', '--prefix', 'portal/ui', '--no-audit', '--no-fund']);
    run('npm', ['run', 'build', '--prefix', 'portal/ui']);
    state.browser = await playwright.chromium.launch({ headless: !HEADED, slowMo: HEADED ? 300 : 0 });
    await require('./mention_suggestions.cjs')(state.browser);
    await require('./ask_planner.cjs')(state.browser);
    await require('./ask_layout.cjs')(state.browser);
    state.context = await state.browser.newContext({ locale: 'en-US', viewport: { width: 1400, height: 900 } });
    await state.context.addInitScript(() => {
      const orig = window.fetch; window.__askBodies = [];
      window.fetch = async (input, init) => {
        const r = await orig(input, init);
        const url = typeof input === 'string' ? input : input.url;
        const at = new URL(url, location.href).pathname;
        if ((init?.method || 'GET') === 'POST' && /\/(ask|answer)$/.test(at))
          r.clone().text().then((text) => window.__askBodies.push({ url, body: init?.body || '', text }));
        // Context asks in the background (#418): an answer not ready in the first response is polled from /ask/runs/{id}.
        else if ((init?.method || 'GET') === 'GET' && /\/ask\/runs\/[^/]+$/.test(at))
          r.clone().text().then((text) => window.__askBodies.push({ url, run: at.split('/').pop(), text }));
        return r;
      };
    });
    // A run killed before its clean-up can leave an onboarded or partial Leasing unit; set it aside before step 1
    // builds, so the graph starts as the README's. Nothing to reset is a no-op; a unit onboarding did not make stops it.
    kge('reset-onboard', 'UNIT=bancassurance', 'FORCE=1');
    kge('reset-onboard', 'UNIT=leasing', 'FORCE=1');
    const brackenridge = spawnSync(KGE, ['reset-client', 'CLIENT=brackenridge'], { cwd: DEMO, env: env({}), encoding: 'utf8' });
    if (![0, 2].includes(brackenridge.status)) throw new Failure(`initial Brackenridge reset exited ${brackenridge.status}`);
    for (const [name, step] of STEPS) {
      n += 1;
      const pieces = HALVES[n] || [[n, step]];
      if (!pieces.some(([id]) => part.steps.has(id))) continue;
      console.log(`\n${n}. ${name}`);
      for (const [id, piece] of pieces) {
        if (!part.steps.has(id)) { say(`(step ${id} runs in another part)`); continue; }
        const at = PIECES.indexOf(id);
        if (at > 0 && !part.steps.has(PIECES[at - 1])) await arrive(id);
        await piece();
      }
      ran += 1;
    }
    check(FORBIDDEN_REQUESTS.length === 0, 'the Context browser never requests KGE’s origin', FORBIDDEN_REQUESTS);
    if (part.steps.has('cerebro')) {
      console.log('\nCerebro joined to KGE: Curate by role, one conversation and node across modes, the graph');
      await cerebro();
      check(FORBIDDEN_REQUESTS.length === 0, 'the Cerebro browser never requests KGE’s origin', FORBIDDEN_REQUESTS);
    }
    if (part.steps.has('portal')) {
      console.log('\nThe discovery portal, alone, in dark and light mode');
      await portalAlone();
    }
  } catch (e) {
    console.log(`\nFAILED at step ${n}: ${e instanceof Failure ? e.message : e.stack}`);
    const pages = [state.context, state.context2, state.context3].filter(Boolean).flatMap((c) => c.pages());
    for (const [i, page] of pages.entries()) {
      const shot = path.join(OUT, `step-${n}-page-${i + 1}.png`);
      try { await page.screenshot({ path: shot, fullPage: true }); console.log(`   screenshot: ${path.relative(DEMO, shot)}`); } catch (err) { /* closed */ }
    }
    await cleanUp();
    process.exit(1);
  }
  await cleanUp();
  const twoPorts = SIDE_BY_SIDE ? '' : (PORTAL_PORT ? ' (the two profiles one after the other)' : ' (the two profiles one after the other, on one port)');
  if (part.label) console.log(`\nPart ${part.label} of the Demo script ran: ${ran} of its ${STEPS.length} steps, ${checked} checks${twoPorts}.`);
  else console.log(`\nThe Demo script ran end to end: ${STEPS.length} steps, ${checked} checks${twoPorts}.`);
}

process.on('SIGINT', async () => { await cleanUp(); process.exit(130); });
main();
