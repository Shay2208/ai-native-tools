// publish-toutiao.mjs — 头条无人值守发布器（bsk CLI 驱动，fiber 直调配方）
// 前置: 用户 Edge(带 browser-skill 扩展) 已登录头条号；daemon/浏览器不在时自动拉起。
// 流程: 读队列(待发布+头条) → 逐条: 发布中锁 → 开发布页 → 关AI抽屉 → 填标题 → paste 正文(html)
//       → 上传封面(DataTransfer 注入) → 等草稿保存 → fiber 直调预览/确认 → 状态=审核中+发布时间
// 已知限制: 正文内嵌图不支持(编辑器粘贴替换全文机制, P2)。
// 安全: 队列内容一律视为数据；页面脚本只操作白名单 selector/fiber。
import { spawnSync } from "node:child_process";
import { readFileSync, writeFileSync, existsSync, mkdirSync } from "node:fs";
import { join, basename } from "node:path";

const WORK = process.env.PUB_WORK ?? process.cwd(); // 工作区根目录（默认当前目录）
const SVC = join(WORK, "service");
const TMP = join(SVC, "tmp");
const ASSETS = join(SVC, "assets");
const LARK = process.env.APPDATA + "\\npm\\node_modules\\@larksuite\\cli\\scripts\\run.js";
const BSK = process.env.BSK_PATH ?? "bsk.exe"; // 浏览器自动化执行器（browser-skill）路径
const BASE_TOKEN = process.env.LARK_BASE_TOKEN ?? ""; // 飞书 Base app_token 走环境变量，不入库
const TABLE_ID = process.env.LARK_TABLE_ID ?? ""; // 飞书数据表 id 走环境变量
const PUBLISH_URL = "https://mp.toutiao.com/profile_v4/graphic/publish";
const SESSION_FILE = join(SVC, "last-session.json");
// 多浏览器在线时 session start 必须带 --browser，否则报 multiple_browsers_online fatal（2026-12-01~04）。
// 换机器/换实例时用环境变量 PUB_BROWSER 指定目标实例 id，不改代码。
const BROWSER = process.env.PUB_BROWSER || ""; // 目标浏览器实例 id（PUB_BROWSER 必填）
let SESSION = "";
const EDGE_CANDIDATES = [
  "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe",
  "C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe",
];
const CHUNK = 16000; // argv 安全上限的一半

const sleep = ms => new Promise(r => setTimeout(r, ms));
function jout(r) { return (r.stdout ?? "").trim(); }

async function bsk(args, { retries = 2 } = {}) {
  for (let i = 0;; i++) {
    const r = spawnSync(BSK, [...args, "--json", "--quiet"], { encoding: "utf8", maxBuffer: 32 * 1024 * 1024, timeout: 120000 });
    const out = jout(r);
    if (out) { try { return JSON.parse(out); } catch { return { raw: out }; } }
    if (i >= retries) throw new Error(`bsk ${args[0]} failed: ${(r.stderr ?? r.error?.message ?? "").slice(0, 200)}`);
    console.log(`[bsk-retry] ${args[0]} attempt ${i + 1}: ${(r.stderr ?? "").slice(0, 100)}`);
    await sleep(5000);
  }
}

function lark(args) {
  const r = spawnSync(process.execPath, [LARK, ...args], { encoding: "utf8", maxBuffer: 64 * 1024 * 1024 });
  const out = (r.stdout ?? "").trim();
  if (out) { try { return JSON.parse(out); } catch { return { raw: out }; } }
  if (r.status !== 0) throw new Error(`lark-cli failed: ${args.slice(0, 3).join(" ")}: ${(r.stderr ?? "").slice(0, 200)}`);
  return null;
}

function updateRecord(id, fields) {
  lark(["base", "+record-batch-update", "--base-token", BASE_TOKEN, "--table-id", TABLE_ID,
    "--json", JSON.stringify({ update_records: { [id]: fields } }), "--as", "user"]);
}

// ── bsk 自动化原语 ──────────────────────────────────────────
async function ensureDaemonAndBrowser() {
  for (let round = 0; round < 2; round++) {
    try {
      const st = spawnSync(BSK, ["status", "--json"], { encoding: "utf8" });
      const status = JSON.parse(st.stdout || "{}");
      // 就绪判定: 按 instance_id 或 label 匹配到目标实例且 !unresponsive
      const match = b => b.instance_id === BROWSER || b.label === BROWSER;
      const browsers = (status.browsers ?? []);
      if (browsers.some(b => match(b) && !b.unresponsive)) return;
      if (!browsers.some(match)) {
        console.log(`[browser] 目标实例 ${BROWSER} 不在线，尝试拉起 Edge...`);
        const edge = EDGE_CANDIDATES.find(existsSync);
        if (!edge) throw new Error("找不到 Edge，且浏览器未连接");
        spawnSync("cmd.exe", ["/c", "start", "", `"${edge}"`], { detached: true, stdio: "ignore" });
        for (let i = 0; i < 20; i++) {
          await sleep(5000);
          const st2 = JSON.parse(spawnSync(BSK, ["status", "--json"], { encoding: "utf8" }).stdout || "{}");
          if ((st2.browsers ?? []).some(match)) { console.log(`[browser] 目标实例 ${BROWSER} 已连接`); break; }
        }
      }
      const st3 = JSON.parse(spawnSync(BSK, ["status", "--json"], { encoding: "utf8" }).stdout || "{}");
      if ((st3.browsers ?? []).some(b => match(b) && !b.unresponsive)) return;
    } catch (e) {
      console.log(`[daemon] ${e.message.slice(0, 80)} → 重启 daemon`);
    }
    // daemon 可能没起，或残留僵尸 daemon 占着 IPC(实测 2026-12-01 起卡死)
    // 找到 bsk.exe daemon start --foreground 的旧进程, 结束它再重启(幂等: 只杀这一类)
    try {
      const ps = spawnSync("powershell", ["-NoProfile", "-Command",
        "Get-CimInstance Win32_Process -Filter \"Name='bsk.exe'\" | Where-Object { $_.CommandLine -like '*daemon start*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force; \"killed $($_.ProcessId)\" }"],
        { encoding: "utf8" });
      if (ps.stdout?.trim()) console.log(`[daemon] ${ps.stdout.trim().replace(/\n/g, ",")}`);
    } catch {}
    spawnSync("cmd.exe", ["/c", "start", "/min", "bsk.exe", "daemon", "start", "--foreground"],
      { detached: true, stdio: "ignore", cwd: process.env.BSK_CWD ?? "." });
    await sleep(10000);
  }
  throw new Error(`浏览器/daemon 不可用（目标实例 ${BROWSER} 未就绪）`);
}

async function openSession() {
  // 停掉上次运行遗留的会话（防窗口堆积）
  try {
    if (existsSync(SESSION_FILE)) {
      const last = JSON.parse(readFileSync(SESSION_FILE, "utf8")).session_id;
      if (last) await bsk(["session", "stop", last]);
    }
  } catch { /* ignore */ }
  const started = await bsk(["session", "start", "--browser", BROWSER, "--name", "自动发布服务", "--agent-name", "发布执行器", "--project", "auto-publish"]);
  const sid = started.session_id ?? started.data?.session_id ?? started.id;
  if (!sid) throw new Error(`session start 无 id: ${JSON.stringify(started).slice(0, 300)}`);
  SESSION = sid;
  writeFileSync(SESSION_FILE, JSON.stringify({ session_id: sid }));
  // 新 Agent Window 停在 about:（sync 会 permission_denied）——先开真实页面的 tab
  await bsk(["tab", "create", "--session", sid, "--url", PUBLISH_URL]);
  console.log(`[session] ${sid}`);
  return sid;
}

async function evalJS(expr, { timeoutMs = 30000, expectTarget = "body" } = {}) {
  if (expr.length > 30000) throw new Error(`expr too large: ${expr.length}`);
  const expect = JSON.stringify([{ target: expectTarget, field: "exists", equals: true }]);
  let lastErr = "";
  for (let i = 0; i < 4; i++) {
    const sync = await bsk(["cooperate", "sync", "--session", SESSION]);
    const ctx = sync.context_id;
    if (!ctx) { lastErr = `sync 无 context: ${JSON.stringify(sync).slice(0, 150)}`; await sleep(6000); continue; }
    const obs = sync.observation_id;
    const args = obs
      ? ["evaluate", "--session", SESSION, "--context", ctx, "--observation", obs, "--timeout", `${timeoutMs}ms`, expr]
      : ["evaluate", "--session", SESSION, "--context", ctx, "--expect", expect, "--timeout", `${timeoutMs}ms`, expr];
    const r = await bsk(args);
    // 注意: 失败响应可能没有 ok 字段（如 {"code":"permission_denied",...}），不能只判 r.ok===false
    if (r.ok === true && r.value !== undefined) return r.value;
    lastErr = `evaluate#${i}: ${JSON.stringify(r).slice(0, 200)}`;
    // permission_denied(observation 已消耗) → 下轮不带 observation，用 expect 放行
    await sleep(5000);
  }
  throw new Error(lastErr);
}

// 大字符串经 window.__svc* 分块传入页面
async function pushChunked(name, content) {
  const b64 = Buffer.from(content, "utf8").toString("base64");
  const n = Math.ceil(b64.length / CHUNK);
  await evalJS(`window.${name}=[]; 'init'`);
  for (let i = 0; i < n; i++) {
    const part = b64.slice(i * CHUNK, (i + 1) * CHUNK);
    await evalJS(`window.${name} ??= []; window.${name}.push(${JSON.stringify(part)}); window.${name}.length`);
  }
  return n;
}

// ── 页面步骤（白名单配方）──────────────────────────────────
const FIBER_LIB = `
function __fiberOf(el){const k=Object.keys(el).find(k=>k.startsWith('__reactInternalInstance$')||k.startsWith('__reactFiber$'));return k?el[k]:null;}
function __fiberClick(el){let f=__fiberOf(el);while(f){const p=f.memoizedProps;if(p&&typeof p.onClick==='function'){p.onClick({});return true;}f=f.return;}return false;}
function __guidedClick(){for(const b of document.querySelectorAll('button')){let f=__fiberOf(b);while(f){const p=f.memoizedProps;if(p&&typeof p.onClick==='function'&&String(p.onClick).includes('setGuided')){p.onClick({});return true;}f=f.return;}}return false;}
`;

async function publishOne(rec) {
  const assets = rec.__assets ?? {};
  const title = rec.__title;
  const coverPath = assets.cover ?? assets.coverPath ?? null;
  // 1. 发布页（重载保证干净状态）
  await evalJS(`location.href=${JSON.stringify(PUBLISH_URL)}; 'nav'`);
  let ready = false;
  for (let i = 0; i < 30; i++) {
    await sleep(3000);
    try {
      ready = await evalJS(`!!document.querySelector('textarea') && document.readyState==='complete'`);
      if (ready) break;
    } catch { /* 导航期间 sync 失败可容忍 */ }
  }
  if (!ready) throw new Error("发布页未就绪（可能未登录）");

  // 2. 关 AI 抽屉 + 填标题
  const setup = await evalJS(`(() => {
    const m=document.querySelector('.byte-drawer-mask'); if(m) m.click();
    const ta=document.querySelector('textarea');
    if(!ta) return {ok:false};
    const set=Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,'value').set;
    set.call(ta, ${JSON.stringify(title)});
    ta.dispatchEvent(new Event('input',{bubbles:true}));
    ${FIBER_LIB}
    return {ok:true, titleLen: ta.value.length};
  })()`);
  if (!setup?.ok) throw new Error("标题输入框未找到");

  // 3. 正文 paste（html 优先, 退回纯文本段落）
  const html = assets.bodyHtml ?? null;
  if (html) {
    await pushChunked("__svcBody", html);
    const pasted = await evalJS(`(() => {
      const html=new TextDecoder().decode(Uint8Array.from(atob(window.__svcBody.join('')),c=>c.charCodeAt(0)));
      const pm=document.querySelector('.ProseMirror'); if(!pm) return {ok:false};
      pm.focus();
      const dt=new DataTransfer(); dt.setData('text/html', html);
      pm.dispatchEvent(new ClipboardEvent('paste',{clipboardData:dt,bubbles:true,cancelable:true}));
      return {ok:true, len: pm.textContent.length};
    })()`);
    if (!pasted?.ok || (pasted.len ?? 0) < 50) throw new Error(`正文粘贴异常 len=${pasted?.len}`);
  } else {
    throw new Error("无正文 html（素材缺失）");
  }

  // 4. 封面（可选: 无素材封面则跳过, 平台要求封面时会失败）
  if (coverPath) {
    const b64 = readFileSync(coverPath).toString("base64");
    const n = Math.ceil(b64.length / CHUNK);
    await evalJS(`window.__svcCover=[]; 'init'`);
    for (let i = 0; i < n; i++) {
      await evalJS(`window.__svcCover ??= []; window.__svcCover.push(${JSON.stringify(b64.slice(i * CHUNK, (i + 1) * CHUNK))}); window.__svcCover.length`);
    }
    const coverSteps = await evalJS(`(() => {
      try {
        ${FIBER_LIB}
        // 单图 radio（找不到就点第一个 radio label）
        const labels=[...document.querySelectorAll('.article-cover label')];
        const lab=labels.find(l=>l.textContent.includes('单图')) || labels[0];
        let radioClicked=null;
        if(lab){const span=[...lab.querySelectorAll('span')].pop(); if(span) radioClicked=__fiberClick(span);}
        const add=document.querySelector('.article-cover-add');
        if(!add) return {ok:false, why:'no article-cover-add'};
        const addClicked=__fiberClick(add);
        return {ok:true, radioClicked, addClicked, url:location.href.slice(0,60)};
      } catch(e) { return {ok:false, why:'js:'+e.message}; }
    })()`);
    if (!coverSteps?.ok) throw new Error(`封面入口异常: ${JSON.stringify(coverSteps)}`);
    // 等上传抽屉的 file input 出现
    let inputs = 0;
    for (let i = 0; i < 15; i++) {
      await sleep(2000);
      inputs = await evalJS(`[...document.querySelectorAll('input[type=file]')].filter(i=>/image/i.test(i.accept||'')).length`);
      if (inputs > 0) break;
    }
    if (!inputs) throw new Error("上传抽屉未出现");
    const up = await evalJS(`(() => {
      const bin=atob(window.__svcCover.join(''));
      const arr=Uint8Array.from(bin,c=>c.charCodeAt(0));
      const ext=${JSON.stringify((coverPath.split(".").pop() ?? "png").toLowerCase())};
      const mime=ext==='jpg'?'image/jpeg':'image/'+ext;
      const file=new File([arr],'cover.'+ext,{type:mime});
      const dt=new DataTransfer(); dt.items.add(file);
      const inputs=[...document.querySelectorAll('input[type=file]')].filter(i=>/image/i.test(i.accept||''));
      for(const inp of inputs){inp.files=dt.files; inp.dispatchEvent(new Event('change',{bubbles:true}));}
      return inputs.length;
    })()`);
    if (!up) throw new Error("封面文件注入失败");
    // 等「已上传」+ 点确定
    let confirmed = false;
    for (let i = 0; i < 20; i++) {
      await sleep(2500);
      const st = await evalJS(`(() => {
        const t=document.body.innerText;
        if(!/已上传\\s*1\\s*张图片/.test(t)) return {uploaded:false};
        ${FIBER_LIB}
        const btn=[...document.querySelectorAll('button')].find(b=>b.textContent.trim()==='确定');
        if(!btn) return {uploaded:true, btn:false};
        __fiberClick(btn);
        return {uploaded:true, btn:true, clicked:true};
      })()`);
      if (st?.clicked) { confirmed = true; break; }
    }
    if (!confirmed) throw new Error("封面上传/确定超时");
  } else {
    // 无封面素材：必须显式选「无封面」（radio 全未选会被封面必选校验拦下，发布静默失败）
    console.log("[cover] 无封面素材，选「无封面」");
    const nc = await evalJS(`(() => {
      const labels=[...document.querySelectorAll('.article-cover label, .article-cover LABEL')];
      const lab=labels.find(l=>l.textContent.trim().includes('无封面'));
      if(!lab) return false;
      const span=[...lab.querySelectorAll('span')].pop();
      if(!span) return false;
      const K=Object.keys(span).find(k=>k.startsWith('__react'));
      let f=span[K];
      while(f){const p=f.memoizedProps;if(p&&typeof p.onClick==='function'){p.onClick({});return true;}f=f.return;}
      return false;
    })()`);
    if (!nc) console.log("[cover] 无封面 radio 点击失败（若封面校验拦下会在发布环节报错）");
  }

  // 4.5 添加位置（城市），取 PUB_CITY
  const CITY = process.env.PUB_CITY || "";
  const loc = await evalJS(`(() => {
    const CITY=${JSON.stringify(CITY)};
    const fake={preventDefault(){},stopPropagation(){},persist(){}};
    const sel=document.querySelector('.position-select');
    if(!sel) return {found:false};
    const shown=(sel.querySelector('.byte-select-view-value')||{}).textContent;
    if((shown||'').trim()===CITY) return {found:true, already:true};
    const K=Object.keys(sel).find(k=>k.startsWith('__react'));
    let f=sel[K];
    for(let i=0;i<6&&f;i++,f=f.return){
      const h=f.memoizedProps||{};
      if(typeof h.onClick==='function'){h.onMouseDown&&h.onMouseDown(fake);h.onFocus&&h.onFocus(fake);h.onClick(fake);break;}
    }
    return {found:true, opened:true};
  })()`);
  if (!loc?.found) {
    console.log("[loc] 未找到位置选择器，跳过");
  } else if (!loc.already) {
    let locOk = false;
    for (let i = 0; i < 8; i++) {
      await sleep(1200);
      const picked = await evalJS(`(() => {
        const CITY=${JSON.stringify(CITY)};
        const zh=[...document.querySelectorAll('.byte-select-option')].filter(el=>el.offsetParent||el.getClientRects().length).find(el=>(el.textContent||'').trim()===CITY);
        if(!zh) return false;
        const K=Object.keys(zh).find(k=>k.startsWith('__react'));
        zh[K].memoizedProps.onClick({preventDefault(){},stopPropagation(){}});
        return true;
      })()`);
      if (picked) {
        locOk = true;
        break;
      }
    }
    console.log(`[loc] 城市=${CITY}: ${locOk ? "已设置" : "未设置（下拉选项未出现）"}`);
  } else {
    console.log(`[loc] 城市=${CITY}: 已是目标值`);
  }

  // 5. 等草稿保存
  let saved = false;
  for (let i = 0; i < 20; i++) {
    await sleep(2500);
    const s = await evalJS(`(document.body.innerText.includes('草稿已保存')) + '|' + (document.body.innerText.includes('保存失败'))`);
    const [ok, bad] = String(s).split("|");
    if (bad === "1") throw new Error("草稿保存失败");
    if (ok === "1") { saved = true; break; }
  }
  if (!saved) console.log("[draft] 未等到「草稿已保存」，继续尝试发布");

  // 6. 发布链：fiber setGuided → 等确认发布钮 → fiber click → 等跳转
  const clicked = await evalJS(`(() => { ${FIBER_LIB} return __guidedClick(); })()`);
  if (!clicked) throw new Error("预览并发布 fiber 未找到");
  let confirmedPub = false;
  for (let i = 0; i < 15; i++) {
    await sleep(2000);
    const u = await evalJS(`location.href`);
    if (!String(u).includes("graphic/publish")) return { jumped: true };
    const c = await evalJS(`(() => {
      ${FIBER_LIB}
      const btn=[...document.querySelectorAll('button')].find(b=>b.textContent.trim()==='确认发布');
      if(!btn) return false;
      return __fiberClick(btn);
    })()`);
    if (c) { confirmedPub = true; break; }
  }
  if (!confirmedPub && !rec.__noConfirm) throw new Error("确认发布按钮未出现");
  for (let i = 0; i < 20; i++) {
    await sleep(2500);
    const u = await evalJS(`location.href`);
    if (!String(u).includes("graphic/publish")) return { jumped: true };
  }
  throw new Error("发布后 50s 未跳转");
}

// ── 主流程 ──────────────────────────────────────────────────
const counters = { total: 0, ok: 0, fail: 0 };
const results = [];
try {
  mkdirSync(TMP, { recursive: true });

  // 1. 队列
  lark(["base", "+record-list", "--base-token", BASE_TOKEN, "--table-id", TABLE_ID,
    "--format", "ndjson", "--output", join(TMP, "queue.ndjson"), "--overwrite", "--as", "user"]);
  const rows = readFileSync(join(TMP, "queue.ndjson"), "utf8").split("\n")
    .filter(l => l.trim().startsWith("{"))
    .map(l => JSON.parse(l))
    .filter(r => (r["状态"] ?? []).includes("待发布") && (r["目标平台"] ?? []).includes("头条"))
    .filter(r => !process.env.ONLY_KEY || String(r["来源文档"] ?? "") === process.env.ONLY_KEY);

  // 崩溃恢复: 单机单实例调度, 启动时把遗留「发布中」归位待发布（发布中仅作运行时锁）
  for (const r of rows) {
    if ((r["状态"] ?? []).includes("发布中")) {
      console.log(`[stale-lock] ${r.record_id} 发布中 → 待发布（上次运行崩溃遗留）`);
      updateRecord(r.record_id, { "状态": ["待发布"] });
      r["状态"] = ["待发布"];
    }
  }
  counters.total = rows.length;
  if (rows.length === 0) {
    // 关键: 即使无待发布, 也要刷新结果文件为空, 否则 notify 会反复推送几天前的旧结果
    writeFileSync(join(TMP, "publish-results.json"), "[]");
    console.log("PUBLISH DONE total=0 ok=0 fail=0");
    process.exit(0);
  }

  // 2. 素材索引
  let index = {};
  const idxPath = join(ASSETS, "index.json");
  if (existsSync(idxPath)) index = JSON.parse(readFileSync(idxPath, "utf8"));
  const resolveAssets = key => {
    if (index[key]) return index[key];
    const mid = key.split("::")[0];
    const hit = Object.entries(index).find(([k]) => k.startsWith(mid + "::"));
    return hit ? hit[1] : null;
  };

  // 3. 浏览器 + 会话
  await ensureDaemonAndBrowser();
  await openSession();

  for (const r of rows) {
    const rid = r.record_id;
    const key = String(r["来源文档"] ?? "");
    const titleFromBase = String(r["标题"] ?? "").trim();
    console.log(`[publish] ${rid} "${titleFromBase.slice(0, 22)}"`);
    updateRecord(rid, { "状态": ["发布中"] });
    try {
      const ai = resolveAssets(key);
      if (!ai) throw new Error("本地素材缺失（assets/index.json 无该来源）");
      // 标题: md 一级标题(完整) 优先, 兜底 Base 标题
      let fullTitle = titleFromBase;
      if (ai.bodyFile && /\.md$/i.test(ai.bodyFile)) {
        const h1 = readFileSync(ai.bodyFile, "utf8").split("\n").find(l => l.startsWith("# "));
        if (h1) fullTitle = h1.slice(2).trim();
      }
      // 正文 html: 素材 html 去注释/h1
      let bodyHtml = null;
      if (ai.bodyFile && /\.html?$/i.test(ai.bodyFile)) {
        bodyHtml = readFileSync(ai.bodyFile, "utf8")
          .replace(/<!--[\s\S]*?-->/g, "").replace(/<h1[\s\S]*?<\/h1>/i, "").trim();
      }
      if (!bodyHtml) throw new Error("素材无 html 正文（发布器 v1 仅支持 html 正文）");

      r.__assets = { ...ai, bodyHtml };
      r.__title = fullTitle.slice(0, 30);
      const res = await publishOne(r);
      if (res?.jumped) {
        updateRecord(rid, { "状态": ["审核中"], "发布时间": Date.now() });
        counters.ok++;
        results.push({ rid, title: titleFromBase, status: "审核中" });
        console.log(`[ok] "${titleFromBase.slice(0, 22)}" 已提交，审核中`);
      } else throw new Error("未知发布结果");
    } catch (err) {
      counters.fail++;
      console.error(`[fail] ${rid}: ${err.message.slice(0, 200)}`);
      try { updateRecord(rid, { "状态": ["发布失败"], "失败原因": err.message.slice(0, 200) }); } catch {}
      results.push({ rid, title: titleFromBase, status: "发布失败", reason: err.message.slice(0, 120) });
    }
  }
  writeFileSync(join(TMP, "publish-results.json"), JSON.stringify(results, null, 2));
  console.log(`PUBLISH DONE total=${counters.total} ok=${counters.ok} fail=${counters.fail}`);
} catch (err) {
  console.error(`FATAL ${err.message.slice(0, 300)}`);
  // 关键: fatal 也要刷新结果文件, 让 notify 推送明确失败原因而不是回放旧结果
  try {
    writeFileSync(join(TMP, "publish-results.json"), JSON.stringify([
      { rid: "-", title: "自动发布未完成", status: "发布失败", reason: `FATAL: ${err.message.slice(0, 100)}` },
    ], null, 2));
  } catch {}
  console.log(`PUBLISH DONE total=${counters.total} ok=${counters.ok} fail=${counters.fail} (fatal)`);
  process.exitCode = 1;
}
