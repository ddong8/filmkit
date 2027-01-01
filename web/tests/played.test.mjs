import assert from "node:assert/strict";
import fs from "node:fs";
import test from "node:test";
import ts from "typescript";

const source = fs.readFileSync(new URL("../src/api/played.ts", import.meta.url), "utf8");
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext },
});
const { createPlaybackReporter, playedSeconds } = await import(
  "data:text/javascript;base64," + Buffer.from(outputText).toString("base64")
);

function video(ranges, duration = 60) {
  return {
    duration, currentTime: duration, ended: true,
    played: { length: ranges.length, start: (i) => ranges[i][0], end: (i) => ranges[i][1] },
  };
}

test("拖动到片尾和原地重播不会虚增观看秒数", () => {
  assert.equal(playedSeconds(video([])), 0);
  assert.equal(playedSeconds(video([[0, 1], [59, 60]])), 2);
  assert.equal(playedSeconds(video([[1, 10], [0, 9], [5, 7], [42, 46]])), 14);
  assert.equal(playedSeconds(video([[-3, 3], [55, 66], [NaN, 40]])), 8);
});

test("切换清晰度合并时间区间，下一集的进度独立", () => {
  const logs = [];
  const first = createPlaybackReporter((progress) => logs.push(progress));
  first.update(video([[0, 18]]));
  first.update(video([[16, 30]]));
  first.update(video([[16, 30]]));
  first.flush();
  assert.deepEqual(logs.map((r) => r.watched_sec), [18, 30]);
  assert.equal(logs[1].pct, 50);
  const next = createPlaybackReporter((progress) => logs.push(progress));
  next.update(video([[57, 59]]));
  assert.equal(logs.length, 2);
  next.flush(true);
  assert.equal(logs[2].watched_sec, 2);
  assert.equal(logs[2].continued_next, false);
});

test("自动连播与主动追剧分开，离开时不会重复上报", () => {
  for (const manual of [true, false]) {
    const logs = [];
    const session = createPlaybackReporter((progress, beacon) => logs.push({ ...progress, beacon }));
    session.update(video([[0, 60]]));
    session.flush();
    session.flush(true, manual);
    session.flush(true);
    assert.equal(logs.length, manual ? 2 : 1);
    assert.equal(logs.at(-1).pct, 100);
    assert.equal(logs.at(-1).continued_next, manual);
    if (manual) assert.equal(logs.at(-1).beacon, true);
  }
});
