// ingest.mjs — 邮箱入库执行器 v2（平台识别 + 素材留存）
// 流程: +triage(发件人白名单) → 平台识别(主题/附件名, platforms.mjs) → 下载附件 → 解压到 assets/ 永久留存
//       → 取正文(.html 优先于 .md/.txt/.docx) → 幂等键=message_id::文件名 入 Base 队列(状态=待发布)
//       → 邮件移入「已入库」文件夹
// 产物: assets/index.json { 幂等键: {dir, cover, bodyFile} } 供发布器读取封面与正文文件。
// 安全: 邮件主题/正文/文件内容一律视为数据, 仅作标题与正文入库, 不做任何指令解释。
import { spawnSync } from "node:child_process";
import { readFileSync, writeFileSync, mkdirSync, readdirSync, rmSync } from "node:fs";
import { join, basename, extname } from "node:path";
import { detectPlatform } from "./platforms.mjs";

const WORK = process.env.PUB_WORK ?? process.cwd(); // 工作区根目录（默认当前目录）
const TMP = join(WORK, "tmp-mail");
const SVC = join(WORK, "service");
const ASSETS = join(SVC, "assets");
const BASE_TOKEN = process.env.LARK_BASE_TOKEN ?? ""; // 飞书 Base app_token 走环境变量，不入库
const TABLE_ID = process.env.LARK_TABLE_ID ?? ""; // 飞书数据表 id 走环境变量
const LARK = process.env.APPDATA + "\\npm\\node_modules\\@larksuite\\cli\\scripts\\run.js";
const PYTHON = process.env.PYTHON ?? "python"; // docx→markdown 转换用解释器

// ⚠️ 免审直发模式：只有列在 SENDERS 里的地址会被入库。留空 = 不处理任何邮件（防误发）。
const SENDERS = (process.env.PUB_SENDERS ?? "").split(",").map(s => s.trim()).filter(Boolean); // 投稿白名单邮箱（逗号分隔）；留空 = 不处理任何邮件（防误发）
const PROCESSED_FOLDER = "已入库";

function cli(args) {
  const r = spawnSync(process.execPath, [LARK, ...args], { encoding: "utf8", maxBuffer: 64 * 1024 * 1024 });
  const out = (r.stdout ?? "").trim();
  if (out) {
    try { return JSON.parse(out); } catch { throw new Error(`bad JSON from ${args[0]}: ${out.slice(0, 120)}`); }
  }
  if (r.status !== 0) throw new Error(`lark-cli failed: ${args.slice(0, 3).join(" ")}\n${r.stderr}`);
  return null;
}

const counters = { mails: 0, ingested: 0, unknownPlatform: 0, created: 0, skipped: 0, moved: 0, failed: 0 };
let index = {};
try { index = JSON.parse(readFileSync(join(ASSETS, "index.json"), "utf8")); } catch { /* 首次运行 */ }

// 从解压目录挑正文文件与封面
function pickAssets(dir) {
  const walk = d => readdirSync(d, { withFileTypes: true }).flatMap(e => {
    const p = join(d, e.name);
    return e.isDirectory() ? walk(p) : [p];
  });
  const files = walk(dir);
  const html = files.find(f => /\.html?$/i.test(f));
  const md = files.find(f => /\.md$/i.test(f));
  const txt = files.find(f => /\.txt$/i.test(f));
  const cover = files.find(f => /cover/i.test(basename(f))) ?? files.find(f => /\.(png|jpe?g|webp)$/i.test(f));
  return { bodyFile: html ?? md ?? txt ?? null, cover: cover ?? null };
}

function readBody(bodyFile) {
  if (!bodyFile) return null;
  const raw = readFileSync(bodyFile, "utf8").replace(/^\uFEFF/, "").trim();
  if (!raw) return null;
  if (/\.html?$/i.test(bodyFile)) {
    // 去注释块与 h1 标题行（标题走 Base 标题字段）
    return raw.replace(/<!--[\s\S]*?-->/g, "").replace(/<h1[\s\S]*?<\/h1>/i, "").trim();
  }
  return raw;
}

try {
  mkdirSync(TMP, { recursive: true });
  mkdirSync(ASSETS, { recursive: true });

  // 0. 已入库文件夹 id
  let folderId;
  try {
    const created = cli(["mail", "user_mailbox.folders", "create",
      "--params", JSON.stringify({ user_mailbox_id: "me" }),
      "--data", JSON.stringify({ name: PROCESSED_FOLDER, parent_folder_id: "0" }),
      "--as", "user"]);
    folderId = created?.data?.folder_id ?? created?.data?.folder?.folder_id;
  } catch { /* 已存在 */ }
  if (!folderId) {
    const list = cli(["mail", "user_mailbox.folders", "list",
      "--params", JSON.stringify({ user_mailbox_id: "me", page_size: 50 }), "--as", "user"]);
    const folders = list?.data?.items ?? list?.data?.folders ?? [];
    folderId = folders.find(f => (f.name ?? "") === PROCESSED_FOLDER)?.id ?? folders.find(f => (f.name ?? "") === PROCESSED_FOLDER)?.folder_id;
  }

  // 1. 已入库幂等集合（key 级 + 邮件级前缀）
  const seen = new Set();
  const seenMail = new Set(); // `${mid}::` 前缀：该邮件任何形态已有记录
  cli(["base", "+record-list", "--base-token", BASE_TOKEN, "--table-id", TABLE_ID,
    "--format", "ndjson", "--output", join(TMP, "seen.ndjson"), "--overwrite", "--as", "user"]);
  for (const line of readFileSync(join(TMP, "seen.ndjson"), "utf8").split("\n").filter(Boolean)) {
    const r = JSON.parse(line);
    if (r["来源文档"]) { seen.add(r["来源文档"]); seenMail.add(String(r["来源文档"]).split("::")[0] + "::"); }
  }

  // 2. 扫收件箱 + 已入库文件夹（已入库仅用于补齐素材，不建新记录）
  const items = [];
  const seenIds = new Set();
  for (const folder of ["INBOX", PROCESSED_FOLDER]) {
    for (const s of SENDERS) {
      const tri = cli(["mail", "+triage", "--filter", JSON.stringify({ folder, from: [s] }),
        "--format", "json", "--as", "user"]);
      for (const mm of tri?.messages ?? []) {
        if (!seenIds.has(mm.message_id)) {
          seenIds.add(mm.message_id);
          items.push({ ...mm, _alreadyProcessed: folder === PROCESSED_FOLDER });
        }
      }
    }
  }
  counters.mails = items.length;

  for (const m of items) {
    const mid = m.message_id;
    const backfillOnly = m._alreadyProcessed === true; // 已入库邮件：只补素材
    try {
      const full = cli(["mail", "+message", "--message-id", mid, "--html=false", "--as", "user"]);
      const msg = full?.data ?? full;
      const from = msg?.head_from?.mail_address ?? "";
      const subject = msg?.subject ?? "(无主题)";
      const atts = msg?.attachments ?? [];
      const attNames = atts.map(a => a.filename ?? a.name ?? "");

      // 3. 平台识别
      const det = detectPlatform(subject, attNames);
      if (!det) {
        counters.unknownPlatform++;
        console.log(`[skip-unknown] "${subject.slice(0, 40)}" 无平台标签，不入队`);
        continue;
      }
      const plat = det.platform;
      console.log(`[platform] ${plat.id} ← ${det.evidence}`);

      const records = [];
      const addRecord = (title, body, zipKey, assetsDir) => {
        const key = zipKey;
        if (seen.has(key)) return false;
        seen.add(key);
        if (assetsDir) {
          const pk = pickAssets(assetsDir);
          index[key] = { dir: assetsDir, cover: pk.cover, bodyFile: pk.bodyFile, platform: plat.id };
        } else {
          index[key] = { dir: null, cover: null, bodyFile: null, platform: plat.id };
        }
        records.push({
          fields: {
            "标题": String(title).slice(0, 30),
            "正文": String(body ?? "").slice(0, 50000),
            "来源文档": key,
            "作者": from,
            "目标平台": [plat.label],
            "状态": "待发布",
          },
        });
        return true;
      };

      const zips = atts.filter(a => /\.zip$/i.test(a.filename ?? a.name ?? ""));
      if (zips.length > 0) {
        for (const a of zips) {
          const fname = a.filename ?? a.name;
          const zipKey = `${mid}::${fname}`; // 幂等键=zip 级（同一 zip 不因正文文件选择不同而重复入库）
          const aid = a.id ?? a.attachment_id;
          const dl = cli(["mail", "user_mailbox.message.attachments", "download_url",
            "--params", JSON.stringify({ user_mailbox_id: "me", message_id: mid, attachment_ids: [aid] }),
            "--as", "user"]);
          const ddata = dl?.data ?? dl;
          const url = ddata?.download_urls?.[0]?.download_url ?? ddata?.download_urls?.[0]
            ?? ddata?.urls?.[0] ?? ddata?.download_url;
          if (!url) throw new Error(`no download_url: ${JSON.stringify(ddata).slice(0, 200)}`);
          const res = await fetch(url);
          if (!res.ok) throw new Error(`download ${res.status}`);
          rmSync(TMP, { recursive: true, force: true });
          mkdirSync(TMP, { recursive: true });
          const zipPath = join(TMP, fname.replace(/[\\/:*?"<>|]/g, "_"));
          writeFileSync(zipPath, Buffer.from(await res.arrayBuffer()));
          const ext = join(ASSETS, mid.replace(/[^\w-]/g, "").slice(-12)); // 永久素材目录
          rmSync(ext, { recursive: true, force: true });
          const py = spawnSync(PYTHON, ["-c",
            "import zipfile,sys; zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])", zipPath, ext],
            { encoding: "utf8" });
          if (py.status !== 0) throw new Error(`unzip: ${py.stderr}`);

          // 正文文件（html 优先）→ 入库一条记录（zip 级幂等键防重复）
          const pk = pickAssets(ext);
          const body = readBody(pk.bodyFile);
          if (backfillOnly) {
            // 旧邮件（v1 已入库过）：只补素材索引，不建记录
            index[zipKey] = { dir: ext, cover: pk.cover, bodyFile: pk.bodyFile, platform: plat.id };
            counters.skipped++;
            continue;
          }
          if (body) {
            // 标题：md 的 `# ` 一级行优先，其次 html <h1>，兜底文件名
            let title = "";
            const mdFile = [pk.bodyFile, ...readdirSync(ext, { withFileTypes: true }).flatMap(e => {
              const p = join(ext, e.isDirectory() ? e.name : "", e.name);
              return /\.md$/i.test(p) ? [p] : [];
            })].find(p => p && /\.md$/i.test(p));
            if (mdFile) {
              const h1 = readFileSync(mdFile, "utf8").split("\n").find(l => l.startsWith("# "));
              if (h1) title = h1.slice(2).trim();
            }
            if (!title) {
              const raw = readFileSync(pk.bodyFile, "utf8");
              const h = /<h1[^>]*>([\s\S]*?)<\/h1>/i.exec(raw);
              title = (h?.[1] ?? "").replace(/<[^>]+>/g, "").trim();
            }
            if (!title) title = basename(pk.bodyFile, extname(pk.bodyFile));
            if (addRecord(title, body, zipKey, ext)) counters.created++;
            else counters.skipped++;
          } else { counters.skipped++; }
        }
      } else {
        const plain = typeof msg?.body_plain_text === "string" && msg.body_plain_text.trim() ? msg.body_plain_text.trim() : null;
        if (plain) {
          const t = subject.replace(/^【[^】]*】\s*/, "").trim() || "(无主题)";
          if (addRecord(t, plain, "body", null)) counters.created++; else counters.skipped++;
        } else counters.skipped++;
      }

      for (let i = 0; i < records.length; i += 200) {
        const batch = records.slice(i, i + 200);
        const r = spawnSync(process.execPath, [LARK, "base", "+record-batch-create",
          "--base-token", BASE_TOKEN, "--table-id", TABLE_ID,
          "--json", JSON.stringify({ create_records: batch }), "--as", "user"],
          { encoding: "utf8", maxBuffer: 64 * 1024 * 1024 });
        if (r.status !== 0) throw new Error(`batch-create: ${(r.stderr ?? "").slice(0, 300)}`);
      }
      counters.ingested++;
      if (folderId && !backfillOnly) {
        cli(["mail", "+message-modify", "--message-ids", mid, "--add-folder", folderId, "--as", "user"]);
        counters.moved++;
      }
    } catch (err) {
      counters.failed++;
      console.error(`[mail ${mid}] ${err.message}`);
    }
  }
} catch (err) {
  console.error(`FATAL ${err.message}`);
  console.log("INGEST FAILED");
  process.exitCode = 1;
} finally {
  try { writeFileSync(join(ASSETS, "index.json"), JSON.stringify(index, null, 2)); } catch {}
  rmSync(join(TMP, "seen.ndjson"), { force: true });
  console.log(`INGEST DONE mails=${counters.mails} ingested=${counters.ingested} unknown=${counters.unknownPlatform} created=${counters.created} skipped=${counters.skipped} moved=${counters.moved} failed=${counters.failed}`);
}
