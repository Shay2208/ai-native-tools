// platforms.mjs — 平台识别注册表（预留多平台扩展）
// 识别顺序 = 数组顺序，首个命中的平台生效；无命中 → 拒绝入库（unknown 记日志不入队）。
// 识别依据：邮件主题 + 附件文件名。新增平台只需在 PLATFORMS 追加一项 + 对应 publish-<id>.mjs。
export const PLATFORMS = [
  {
    id: "toutiao",
    label: "头条",
    // 主题命中：【头条GEO内容】/【今日头条】等方括号标签，或含"头条"
    subject: [/【[^】]*(头条|toutiao)[^】]*】/i, /头条/],
    // 附件命中：*-toutiao-geo.zip 之类
    attachment: [/toutiao/i, /头条/],
    publisher: "publish-toutiao.mjs",
  },
  // ── 预留：后续接入其他平台，照抄一个对象即可 ──
  // { id: "wordpress", label: "WordPress", subject: [/【wordpress】/i], attachment: [/wordpress/i], publisher: "publish-wordpress.mjs" },
  // { id: "gzh", label: "公众号", subject: [/【公众号】/], attachment: [/gzh|weixin/i], publisher: "publish-gzh.mjs" },
];

const hit = (text, patterns) => patterns.some(p => p.test(text));

/** @returns {{platform: object, evidence: string} | null} */
export function detectPlatform(subject, attachmentNames) {
  for (const p of PLATFORMS) {
    if (hit(subject ?? "", p.subject)) {
      return { platform: p, evidence: `subject: "${subject}"` };
    }
    for (const a of attachmentNames ?? []) {
      if (hit(a, p.attachment)) return { platform: p, evidence: `attachment: "${a}"` };
    }
  }
  return null;
}
