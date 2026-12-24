import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const WEB_ROOT = path.resolve(import.meta.dirname, "..");
const SRC_ROOT = path.join(WEB_ROOT, "src");

function walkTsFiles(dir) {
  const out = [];
  for (const ent of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, ent.name);
    if (ent.isDirectory()) out.push(...walkTsFiles(p));
    else if (/\.(ts|tsx|css)$/.test(ent.name)) out.push(p);
  }
  return out;
}

const ALL_FILES = walkTsFiles(SRC_ROOT);

test("质检标记区分待复核、动态检查失败和通过", async () => {
  const { default: ts } = await import("typescript");
  const source = fs.readFileSync(path.join(SRC_ROOT, "components/studio/studioConstants.ts"), "utf8");
  const { outputText } = ts.transpileModule(source, {
    compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext },
  });
  const { parseQcBadge } = await import("data:text/javascript;base64," + Buffer.from(outputText).toString("base64"));
  assert.equal(parseQcBadge("comfy_h3+gnm0.82+pending!+fl:model").label, "待复核");
  assert.equal(parseQcBadge("gemini_omni:model:r2v+qc9.0+gnm0.42!").failed, true);
  assert.equal(parseQcBadge("comfy_h3+asr0.00!").label, "质检未过");
  assert.equal(parseQcBadge("comfy_h3+qc8.0r1+gnm0.82").failed, false);
  assert.equal(parseQcBadge("comfy_h3:model"), null);
});

test("系统字体栈（system-ui-fonts）：同时定义中英文 sans 与 mono，防止等宽中文落宋体", () => {
  const css = fs.readFileSync(path.join(SRC_ROOT, "index.css"), "utf8");
  assert.match(css, /--font-sans:.*PingFang SC.*Microsoft YaHei UI.*Noto Sans CJK SC/);
  assert.match(css, /--font-mono:.*SF Mono.*Cascadia Mono.*PingFang SC.*Microsoft YaHei UI/);
  assert.match(css, /overflow-x:\s*clip/);
});

test("全局 ErrorBoundary 已接入应用根节点", () => {
  const mainTsx = fs.readFileSync(path.join(SRC_ROOT, "main.tsx"), "utf8");
  assert.match(mainTsx, /<ErrorBoundary>/);
  assert.ok(fs.existsSync(path.join(SRC_ROOT, "components/ErrorBoundary.tsx")));
});

test("UI 规范：零渐变色、零 Emoji 字符、零 any 类型", () => {
  const gradRe = /bg-gradient-|linear-gradient|radial-gradient/;
  const emojiRe = /[\u{1F300}-\u{1FAFF}\u2600-\u27BF]/u;
  const anyRe = /:\s*any\b|\bas\s+any\b/;

  for (const file of ALL_FILES) {
    const txt = fs.readFileSync(file, "utf8");
    const rel = path.relative(WEB_ROOT, file);
    assert.equal(gradRe.test(txt), false, `禁止渐变色: ${rel}`);
    assert.equal(emojiRe.test(txt), false, `禁止 Emoji/符号字符: ${rel}`);
    if (file.endsWith(".ts") || file.endsWith(".tsx")) {
      assert.equal(anyRe.test(txt), false, `禁止 any 类型: ${rel}`);
    }
  }
});

test("带宽保护：除实时摄像头外，全部 <video> 必须显式设置 preload 策略", () => {
  const videoTagRe = /<video\b[\s\S]*?>/g;
  for (const file of ALL_FILES.filter((f) => f.endsWith(".tsx"))) {
    const txt = fs.readFileSync(file, "utf8");
    const rel = path.relative(WEB_ROOT, file);
    for (const m of txt.matchAll(videoTagRe)) {
      const tag = m[0];
      if (tag.includes("liveCamRef")) continue;
      assert.match(tag, /\bpreload=/, `缺少 preload 策略导致并发拉流风险: ${rel} -> ${tag.slice(0, 80)}`);
    }
  }
});

test("移动端与平板端防溢出/防遮挡关键守卫", () => {
  const appTsx = fs.readFileSync(path.join(SRC_ROOT, "App.tsx"), "utf8");
  assert.match(appTsx, /lg:sticky lg:top-0 lg:z-20/, "顶栏应仅在 lg 及以上吸顶，避免平板端遮挡导航");
  assert.match(appTsx, /<nav className="sticky top-0 z-20/, "移动/平板导航应为 z-20");

  const studioTsx = fs.readFileSync(path.join(SRC_ROOT, "components/StoryboardStudio.tsx"), "utf8");
  assert.match(studioTsx, /flex w-full min-w-0 flex-wrap items-center gap-2/, "剧集控制条必须可折行");
  assert.match(studioTsx, /flex min-w-0 flex-wrap items-center justify-between gap-2/, "BGM/BPM 控制条必须可折行");

  const timelineTsx = fs.readFileSync(path.join(SRC_ROOT, "components/studio/MultiTrackTimeline.tsx"), "utf8");
  assert.match(timelineTsx, /touch-none/, "时间轴裁切手柄必须启用 touch-none");
  assert.match(timelineTsx, /pointercancel/, "时间轴拖拽必须处理 pointercancel");
});

test("已清理历史零引用死代码组件", () => {
  for (const dead of ["ShotWorkbench.tsx", "StoryboardGenerator.tsx", "YamlSubmitter.tsx"]) {
    assert.equal(fs.existsSync(path.join(SRC_ROOT, "components", dead)), false, `应移除死组件: ${dead}`);
  }
});

test("首屏按需拆包与弱网 SSE 增量断点续传守卫", () => {
  const appTsx = fs.readFileSync(path.join(SRC_ROOT, "App.tsx"), "utf8");
  assert.match(appTsx, /const StoryboardStudio = lazy\(/, "StoryboardStudio 必须按需拆包，降低登录页首屏体积");
  assert.match(appTsx, /after=\$\{lastSeq\}/, "SSE 日志必须携带 after 行号实现断线增量续传");
  assert.match(appTsx, /ev\.lastEventId/, "SSE 日志必须消费标准 lastEventId 防重复行");

  const studioTsx = fs.readFileSync(path.join(SRC_ROOT, "components/StoryboardStudio.tsx"), "utf8");
  assert.match(studioTsx, /const MultiTrackTimeline = lazy\(/, "MultiTrackTimeline 必须按需拆包");
  assert.match(studioTsx, /const CandidateCompareModal = lazy\(/, "CandidateCompareModal 必须按需拆包");
  assert.match(studioTsx, /const SeriesCompileModal = lazy\(/, "SeriesCompileModal 必须按需拆包");
  assert.match(studioTsx, /const PropBibleModal = lazy\(/, "PropBibleModal 必须按需拆包");
  assert.match(studioTsx, /const ScriptReviewPanel = lazy\(/, "ScriptReviewPanel 必须按需拆包");
  assert.match(studioTsx, /disabled=\{unavailable\.length > 0 && !episode\.story_confirmed\}/, "未确认且缺素材时禁止点击确认剧情");
});

test("公开放映主页与后台制作中心分流及无 transition-all 守卫", () => {
  const homePath = path.join(SRC_ROOT, "components/theater/CinemaHome.tsx");
  const playerPath = path.join(SRC_ROOT, "components/theater/TheaterPlayer.tsx");
  assert.ok(fs.existsSync(homePath), "缺少 CinemaHome 公开放映主页组件");
  assert.ok(fs.existsSync(playerPath), "缺少 TheaterPlayer 短剧播放器组件");

  for (const p of [homePath, playerPath]) {
    const txt = fs.readFileSync(p, "utf8");
    assert.equal(/\btransition-all\b/.test(txt), false, `禁止 transition-all: ${path.basename(p)}`);
  }
  const appTsx = fs.readFileSync(path.join(SRC_ROOT, "App.tsx"), "utf8");
  assert.match(appTsx, /const TheaterPlayer = lazy\(/, "TheaterPlayer 必须按需拆包");
  assert.match(appTsx, /clean === "\/studio"/, "App 必须把 /studio 独立分流到受保护制作中心");
});
