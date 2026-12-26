// Open built pages in Chrome and check that they work.
//   npm install --no-save playwright-core && node tests/page.mjs docs/*.html
import { chromium } from "playwright-core";
import assert from "node:assert/strict";
import { resolve } from "node:path";

const files = process.argv.slice(2).filter(f => !f.endsWith("index.html"));
assert.ok(files.length, "give at least one page");
const browser = await chromium.launch({ channel: "chrome" });
const problems = [];

async function open(name, viewport, options = {}) {
  const ctx = await browser.newContext({ viewport, offline: true, reducedMotion: "reduce", ...options });
  const p = await ctx.newPage();
  p.on("pageerror", e => problems.push(`${name}: ${e.message}`));
  p.on("request", r => /^https?:/.test(r.url()) && problems.push(`${name}: asked the network for ${r.url()}`));
  return p;
}
const steps = p => p.evaluate(() => [S.step, last()]);

async function controls(file) {
  const p = await open(file, { width: 1440, height: 900 });
  await p.goto("file://" + resolve(file));
  let [at, n] = await steps(p);
  assert.equal(at, n, "opens on the last step");
  await p.click("#next"); assert.equal((await steps(p))[0], 1, "walks from the start");
  for (let i = 2; i <= n; i++) { await p.click("#next"); assert.equal((await steps(p))[0], i); }
  await p.click("#next"); assert.equal((await steps(p))[0], n, "holds on the last step before it wraps");
  await p.keyboard.press("ArrowLeft"); assert.equal((await steps(p))[0], n - 1, "left arrow");
  await p.click("#ticks button:nth-child(2)"); assert.equal((await steps(p))[0], 2, "step button");
  assert.match(await p.locator("#live").textContent(), /^Step 2 of/, "announces the step");
  if (await p.locator('[data-design="after"]').isVisible()) {
    await p.click('[data-design="after"]');
    assert.equal((await steps(p))[0], 2, "keeps the step when the design changes");
  }
  await p.click("#play"); assert.equal(await p.locator("#play").innerText(), "Pause");
  await p.click("#play"); assert.equal(await p.locator("#play").innerText(), "Play");
  const paint = () => p.evaluate(() => getComputedStyle(document.body).backgroundColor);
  const before = await paint(); await p.click("#theme"); assert.notEqual(before, await paint(), "theme switch");
  for (const hash of ["#loss/before/2.5", "#nonsense", "#order/after/-4", "#duplicates/before/x"]) {
    await p.goto("file://" + resolve(file) + hash); await p.reload();
  }
  await p.context().close();
}

async function layout(file, width) {
  const p = await open(`${file} at ${width}px`, { width, height: 900 });
  const url = "file://" + resolve(file);
  await p.goto(url);
  const views = await p.evaluate(() => Object.entries(D.lenses).flatMap(([l, d]) => Object.keys(d).map(k => `${l}/${k}`)));
  for (const view of views) {
    await p.goto(`${url}#${view}/99`); await p.waitForTimeout(40);
    const found = await p.evaluate(() => {
      const out = [], over = document.documentElement.scrollWidth - innerWidth;
      if (over > 0) out.push(`${over}px too wide`);
      if (innerWidth >= 1100) for (const c of document.querySelectorAll(".gives, .now"))
        if (c.scrollHeight > c.clientHeight + 1 || c.scrollWidth > c.clientWidth + 1) out.push(`cut off: ${c.innerText.slice(0, 40)}`);
      if (/\bsafe(ly)?\b/i.test(document.body.innerText)) out.push('says "safe"');
      const v = view(), failed = v.result === "fails", crimson = document.querySelectorAll("#svg .bad, .now .wrong, .now .missing").length;
      if (failed !== crimson > 0) out.push(failed ? "a failing view shows no crimson" : "a view with no failure shows crimson");
      const shown = [...document.querySelectorAll("#svg .lab")].map(t => t.getBoundingClientRect()).filter(r => r.width);
      const hit = shown.some((a, i) => shown.slice(i + 1).some(b => a.left < b.right - 3 && b.left < a.right - 3 && a.top < b.bottom - 5 && b.top < a.bottom - 5));
      if (hit) out.push("two labels overlap");
      if (failed && !document.querySelector("#svg .lab.bad")) out.push("the failure has no label");
      return out;
    });
    if (found.length) problems.push(`${file} ${view} at ${width}px: ${found.join("; ")}`);
  }
  await p.context().close();
}

for (const file of files) await Promise.all([
  controls(file).catch(e => problems.push(`${file}: ${e.message.split("\n")[0]}`)),
  ...[320, 390, 768, 1100, 1280, 1440, 1920].map(w => layout(file, w)),
]);
await browser.close();
console.log(problems.length ? problems.join("\n") : `${files.length} page${files.length > 1 ? "s" : ""} checked, no problems`);
process.exit(problems.length ? 1 : 0);
