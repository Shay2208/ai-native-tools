// notify.mjs — 发布结果飞书推送（lark-cli im +messages-send，bot 身份）
// 用法:
//   node notify.mjs <publish-results.json>     头条日报（旧行为不变，run-daily.ps1 在用）
//   node notify.mjs facebook=<results.json>    Facebook 结果推送（有结果才推，24h 新鲜度同旧）
//   node notify.mjs --alert @<文本文件>         立即推送文本，绕过新鲜度判断（熔断告警/日终统计）
//   以上任意用法可追加 --dry-run：只打印卡片文本，不发送（P0 验收用）
import { spawnSync } from "node:child_process";
import { readFileSync, writeFileSync, unlinkSync, statSync } from "node:fs";
import { join } from "node:path";

const LARK = process.env.APPDATA + "\\npm\\node_modules\\@larksuite\\cli\\scripts\\run.js";
const RECIPIENTS = (process.env.NOTIFY_OPEN_IDS ?? "").split(",").map(s => s.trim()).filter(Boolean); // 推送目标 open_id 列表（环境变量逗号分隔）

function lark(args) {
  const r = spawnSync(process.execPath, [LARK, ...args], { encoding: "utf8", maxBuffer: 16 * 1024 * 1024 });
  const out = (r.stdout ?? "").trim();
  if (out) { try { return JSON.parse(out); } catch { return { raw: out }; } }
  return { raw: (r.stderr ?? "").slice(0, 300), status: r.status };
}

// 中文内容经临时文件传参（规避 argv mojibake）
function postCard(text, { dryRun = false } = {}) {
  if (dryRun) { console.log(`[notify][dry-run] 不发送，卡片文本 ↓\n${text}`); return; }
  const f = join(process.env.TEMP, `svc-notify-${Date.now()}.txt`);
  writeFileSync(f, text);
  for (const to of RECIPIENTS) {
    const r = lark(["im", "+messages-send", "--user-id", to, "--text", `@${f}`, "--as", "bot"]);
    console.log(`[notify] ${to}: ${r.ok ? "sent" : JSON.stringify(r).slice(0, 150)}`);
  }
  try { unlinkSync(f); } catch { /* ignore */ }
}

// 读结果文件 + 24h 新鲜度判断（防陈旧回放）。返回 null = 本轮应静默跳过。
function loadResults(RESULT_FILE, label) {
  let results = [];
  let fresh = false;
  try {
    const st = statSync(RESULT_FILE);
    fresh = (Date.now() - st.mtimeMs) <= 24 * 60 * 60 * 1000;
    results = JSON.parse(readFileSync(RESULT_FILE, "utf8").replace(/^\uFEFF/, ""));
  } catch (e) {
    console.log(`[notify] 跳过: ${label}结果文件不可用 ${String(e.message).slice(0, 80)}`);
    return null;
  }
  if (!fresh) {
    console.log(`[notify] 跳过: ${label}结果文件超过24h未更新, 本轮无新发布, 不重复推送`);
    return null;
  }
  if (results.length === 0) {
    console.log(`[notify] 跳过: ${label}本轮无发布结果`);
    return null;
  }
  return results;
}

const args = process.argv.slice(2);
const dryRun = args.includes("--dry-run");
const now = new Date().toLocaleString("zh-CN", { timeZone: "Asia/Shanghai", hour12: false });

// ── --alert：立即推送文本文件（熔断告警 / 日终统计），绕过新鲜度 ──
const alertIdx = args.indexOf("--alert");
if (alertIdx >= 0) {
  const f = args[alertIdx + 1];
  if (!f) { console.error("[notify] --alert 缺文件参数（--alert @<文本文件>）"); process.exit(2); }
  try {
    const text = readFileSync(f.startsWith("@") ? f.slice(1) : f, "utf8").replace(/^\uFEFF/, "");
    postCard(text, { dryRun });
  } catch (e) {
    console.log(`[notify] 跳过: 告警文件不可用 ${String(e.message).slice(0, 80)}`);
  }
  process.exit(0);
}

// ── facebook=<file>：Facebook 结果推送 ──
const fbArg = args.find(a => a.startsWith("facebook="));
if (fbArg) {
  const results = loadResults(fbArg.slice("facebook=".length), "Facebook");
  if (!results) process.exit(0);
  const okN = results.filter(r => r.status === "已发布").length;
  const lines = [
    `【Facebook 引流结果】${now}`,
    `结果: ${okN}/${results.length} 成功`,
    ...results.map(r => `${r.status === "已发布" ? "✅" : "❌"} ${r.title} — ${r.status}${r.reason ? `（${r.reason}）` : ""}`),
  ];
  postCard(lines.join("\n"), { dryRun });
  process.exit(0);
}

// ── 头条旧路径：行为不变（run-daily.ps1 → node notify.mjs <文件>）──
const RESULT_FILE = args.find(a => !a.startsWith("--") && !a.includes("="));
const results = loadResults(RESULT_FILE, "");
if (!results) process.exit(0);
const okN = results.filter(r => r.status === "审核中").length;
const lines = [
  `【自动发布日报】${now}`,
  `结果: ${okN}/${results.length} 成功`,
  ...results.map(r => `${r.status === "审核中" ? "✅" : "❌"} ${r.title} — ${r.status}${r.reason ? `（${r.reason}）` : ""}`),
];
postCard(lines.join("\n"), { dryRun });
