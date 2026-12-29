// 前端回归测试：读取本地录音期间切歌，晚到的录音不能覆盖新选的歌。
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const html = fs.readFileSync(path.join(__dirname, "..", "index.html"), "utf8");

function source(start, end) {
  const a = html.indexOf(start);
  const b = html.indexOf(end, a + start.length);
  assert.ok(a >= 0 && b > a, "找不到待测代码：" + start);
  return html.slice(a, b);
}

function setup() {
  let resolveFetch;
  const played = [];
  const messages = [];
  const part = { file: "recording", url: "recording.m4a", start: 0, dur: 100, label: "recording" };
  const cafe = { bvid: "cafe-test", cafe: "pick", parts: [part] };
  const cached = new Blob(["cached"]);
  const context = {
    Blob,
    S: { cur: cafe },
    playToken: 1,
    partIdx: 0,
    partStart: 0,
    loadedBvid: "",
    fetch: () => new Promise((resolve, reject) => { resolveFetch = { resolve, reject }; }),
    playBlob: async (blob, offset, token) => { played.push({ blob, offset, token }); },
    setMsg: (m) => messages.push(m),
    $: () => ({ textContent: "" }),
  };
  vm.createContext(context);
  vm.runInContext(
    source("/** 载入并播放第 i 段，从 offset 秒开始。 */", "function cdnUrl(key)") +
    "\nthis.loadPart = loadPart;", context);
  return {
    context, cafe, part, cached, played, messages,
    load: () => vm.runInContext("playToken = 1; loadPart(0, 5, 1)", context),
    switchAway() {
      vm.runInContext("playToken = 2", context);
      context.S.cur = { bvid: "cafe-other", cafe: "pick",
        parts: [{ file: "other", blob: cached, start: 0, dur: 10, label: "other" }] };
      return vm.runInContext("loadPart(0, 0, 2)", context);
    },
    finish() { resolveFetch.resolve({ ok: true, blob: async () => new Blob(["recording"]) }); },
  };
}

test("读取本地录音期间切到另一首歌，晚到的录音不再开播", async () => {
  const t = setup();
  const first = t.load();
  await t.switchAway();
  assert.equal(t.played.length, 1);
  t.finish();
  await first;
  assert.equal(t.played.length, 1);
  assert.equal(t.played[0].blob, t.cached);
  assert.ok(t.part.blob instanceof Blob, "读完的录音仍应留在内存里，下次不用重读");
});

test("没有切歌时，本地录音读完后正常播放", async () => {
  const t = setup();
  const first = t.load();
  t.finish();
  await first;
  assert.equal(t.played.length, 1);
  assert.equal(t.played[0].offset, 5);
  assert.equal(await t.played[0].blob.text(), "recording");
});

test("已读入内存的本地录音可以直接播放", async () => {
  const t = setup();
  t.part.blob = t.cached;
  await t.load();
  assert.equal(t.played.length, 1);
  assert.equal(t.played[0].blob, t.cached);
});
