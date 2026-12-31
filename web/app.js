const $ = (s) => document.querySelector(s);

/* Chrome --app 的原生标题栏在激活 / 失焦时是两种灰。
   页面顶端跟着切，避免标题栏和玻璃之间出现一道台阶。 */
(function () {
  const syncTitlebar = () => document.body.classList.toggle("win-active", document.hasFocus());
  window.addEventListener("focus", syncTitlebar);
  window.addEventListener("blur", syncTitlebar);
  syncTitlebar();
})();

/* 无边框原生壳：显示自绘标题栏，并把三个窗口按钮接到 pywebview */
(function () {
  const shell = new URLSearchParams(location.search).get("shell");
  if (shell !== "webview" && shell !== "electron") return;
  document.body.classList.add("shell-webview");
  // 最大化按钮的图标只认一个地方改，双击标题栏 / Win+↑ 也能同步过来
  const setMaxBtn = (b, on) => {
    if (!b) return;
    b.dataset.max = on ? "1" : "0";
    b.title = on ? "还原" : "最大化";
    b.setAttribute("aria-label", b.title);
  };
  const wire = () => {
    const api = (shell === "electron" && window.appControls)
      || (window.pywebview && window.pywebview.api);
    const bar = document.getElementById("appBar");
    if (!api || !bar || bar.dataset.wired) return;
    bar.dataset.wired = "1";
    const maxBtn = bar.querySelector('button[data-win="max"]');
    // 系统那一侧状态变了（双击拖拽区、Win+↑、贴边分屏）就跟着换图标
    if (typeof api.onMaxState === "function") {
      api.onMaxState((mark) => setMaxBtn(maxBtn, mark === "❐"));
    }
    bar.addEventListener("click", async (e) => {
      const b = e.target.closest("button[data-win]");
      if (!b) return;
      const act = b.dataset.win;
      if (act === "min") api.minimize();
      else if (act === "max") {
        const st = await api.toggleMax();
        setMaxBtn(b, st === true || st === "❐" || st === "max");
      } else if (act === "close") api.close();
    });
  };
  window.addEventListener("pywebviewready", wire);
  wire();

  if (shell === "electron" && window.appControls && typeof window.appControls.onOpenDir === "function") {
    window.appControls.onOpenDir(() => { openOutDir(); });
  }
  // 常驻后台只有桌面壳做得到（要托盘图标），浏览器里不摆这个选项
  if (shell === "electron" && window.appControls
      && typeof window.appControls.setBackground === "function") {
    const bgRow = document.getElementById("bgRow");
    if (bgRow) bgRow.hidden = false;
    const chip = document.getElementById("bgChip");
    if (chip) chip.hidden = false;
  }
})();

/* ---------- 平台识别（按域名精确匹配，和后端一致） ---------- */
const HOSTS = [
  [["douyin.com", "iesdouyin.com"], "抖音"],
  [["bilibili.com", "b23.tv"], "B站"],
  [["xiaohongshu.com", "xhslink.com", "xhslink.cn"], "小红书"],
  [["kuaishou.com", "gif.kuaishou.com", "kwai.com", "chenzhongtech.com"], "快手"],
  [["weibo.com", "weibo.cn", "t.cn"], "微博"],
  [["ixigua.com"], "西瓜视频"],
  [["acfun.cn"], "AcFun"],
  [["xinpianchang.com"], "新片场"],
  [["tiktok.com"], "TikTok"],
  [["instagram.com", "instagr.am"], "Instagram"],
  [["youtube.com", "youtu.be"], "YouTube"],
  [["twitter.com", "x.com", "t.co"], "X"],
  [["vimeo.com"], "Vimeo"],
  [["twitch.tv"], "Twitch"],
  [["reddit.com", "redditmedia.com", "redd.it"], "Reddit"],
  [["channels.weixin.qq.com", "weixin.qq.com"], "视频号"],
  // 音乐：和视频同一个框，识别出来直接走音乐通道
  [["music.163.com"], "网易云"],
  [["y.qq.com", "i.y.qq.com", "c.y.qq.com"], "QQ音乐"],
  [["kugou.com", "m.kugou.com"], "酷狗音乐"],
  [["suno.com", "suno.ai"], "Suno"],
  [["hongguoduanju.com", "novelquickapp.com"], "红果短剧"],
];
const ALL_HOSTS = HOSTS.flatMap((h) => h[0]).sort((a, b) => b.length - a.length);

/* 境外站：没梯子就下不动。按域名认，等解析结果出来再说就晚了 */
const OVERSEAS_HOSTS = [
  "youtube.com", "youtu.be", "tiktok.com", "instagram.com", "instagr.am",
  "twitter.com", "x.com", "t.co", "vimeo.com", "twitch.tv",
  "reddit.com", "redditmedia.com", "redd.it", "suno.com", "suno.ai",
];
function hitsOverseas(urls) {
  return (urls || []).some((u) => {
    let h = "";
    try { h = new URL(u).hostname.toLowerCase(); } catch (e) { return false; }
    return OVERSEAS_HOSTS.some((d) => h === d || h.endsWith("." + d));
  });
}

/* 只吃 ASCII，避免把紧随其后的中文一起吞进来 */
const URL_RE = /https?:\/\/[A-Za-z0-9\-._~:/?#[\]@!$&'()*+,;=%]+/gi;
const BARE_RE = new RegExp(
  "(?<![A-Za-z0-9@._%/-])((?:[A-Za-z0-9-]+\\.)*(?:" +
  ALL_HOSTS.map((h) => h.replace(/\./g, "\\.")).join("|") +
  ")(?::\\d+)?(?:/[A-Za-z0-9\\-._~:/?#[\\]@!$&'()*+,;=%]*)?)",
  "gi"
);

let cfg = {};
let autoPaste = localStorage.getItem("autoPaste") !== "0";
let supportRendered = false;

/* 这些提示其实都在说「先去登录」，给个按钮直接跳过去。
   认平台靠文案里的名字——后端抛的就是人话，比另开一套错误码省事。 */
const LOGIN_HINTS = [
  ["music_qqmusic", /QQ\s*音乐/i],
  ["music_netease", /网易云/],
  ["xiaohongshu", /小红书/],
  ["instagram", /Instagram/i],
  ["suno", /Suno/i],
  ["douyin", /抖音/],
  ["kuaishou", /快手/],
  ["bilibili", /B\s*站|哔哩/],
  ["weibo", /微博/],
  ["quark", /夸克/],
  ["uc", /UC\s*(网盘|账号|云盘)/i],
  ["xunlei", /迅雷/],
  ["pan115", /115\s*网盘/],
  ["c139", /移动云盘|139\s*云盘/],
  ["guangya", /光雅/],
  ["123pan", /123\s*云盘/i],
  ["baidu", /百度网盘/],
];

/* 返回要跳到的平台 id；"" 表示「确实要登录，但没认出是哪家」；null 表示不是这类提示。
   成功类的句子（已登录/登录完）一律不挂按钮。 */
function loginTargetOf(msg) {
  const s = String(msg || "");
  if (!s || /已登录|登录成功|登录完/.test(s)) return null;
  if (!/(登录|登陆|cookie|账号)/i.test(s)) return null;
  if (!/(必须|需要|先|未登|没登|才有|才能|不给|下不了|失效|过期)/.test(s)) return null;
  for (const [pid, re] of LOGIN_HINTS) if (re.test(s)) return pid;
  return "";
}

function toast(msg, ms = 2400, action) {
  const t = $("#toast");
  t.classList.remove("has-act");
  t.textContent = msg;
  if (!action) {
    const pid = loginTargetOf(msg);
    if (pid !== null) action = { label: "去登录", fn: () => openAcct(pid) };
  }
  if (action && action.label && typeof action.fn === "function") {
    // 带按钮的提示要多留一会儿，不然还没抬手就没了
    ms = Math.max(ms, 6000);
    t.classList.add("has-act");
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = action.label;
    b.onclick = () => { t.classList.remove("on"); action.fn(); };
    t.appendChild(b);
  }
  t.classList.add("on");
  clearTimeout(t._h);
  t._h = setTimeout(() => t.classList.remove("on"), ms);
}

function cleanUrl(u) {
  u = u.trim().replace(/[.,;:!?)\]}'"<>，。、；：！？）】》」』…–—]+$/, "");
  if (!/^https?:\/\//i.test(u)) u = "https://" + u;
  return u;
}

function urlsIn(text) {
  text = text || "";
  const spans = [];
  const hits = [];
  let m;
  URL_RE.lastIndex = 0;
  while ((m = URL_RE.exec(text))) {
    spans.push([m.index, m.index + m[0].length]);
    hits.push([m.index, cleanUrl(m[0])]);
  }
  BARE_RE.lastIndex = 0;
  while ((m = BARE_RE.exec(text))) {
    const at = m.index + (m[0].length - m[1].length);
    if (spans.some(([a, b]) => at >= a && at < b)) continue;
    hits.push([at, cleanUrl(m[1])]);
  }
  hits.sort((a, b) => a[0] - b[0]);
  const out = [];
  // 软件自己的地址（/push 书签回链）不是素材，别把它变成一条必然失败的下载任务
  hits.forEach(([, u]) => { if (!isSelfUrl(u) && !out.includes(u)) out.push(u); });
  return out;
}

function isSelfUrl(u) {
  try {
    const x = new URL(u);
    const h = x.hostname.toLowerCase();
    const port = +x.port;
    if (h !== "127.0.0.1" && h !== "localhost" && h !== "[::1]") return false;
    return x.pathname === "/push" || (port >= 8765 && port <= 8785);
  } catch (e) { return false; }
}

function platformOf(url) {
  let h = "";
  try { h = new URL(url).hostname.toLowerCase(); } catch (e) { return null; }
  for (const [list, name] of HOSTS) {
    for (const d of list) if (h === d || h.endsWith("." + d)) return name;
  }
  // 域名不认识不代表下不了：m3u8 / mp4 这种直链单独一条路，
  // 后端也是同一个判断（core.detect_platform → hls.looks_like）
  let path = "";
  try { const u = new URL(url); path = (u.pathname + u.search).toLowerCase(); } catch (e) {}
  if (/\.(m3u8|m3u|mpd|mp4|m4v|mov|mkv|webm|flv|ts|m4s|m4a|mp3|aac|flac|wav|ogg|opus)(\?|#|$)/.test(path)
      || /(^|[?&])(format=m3u|format=mpd)/.test(path)) return "直链 / HLS";
  return null;
}

// 音乐链接再细分一下：歌单会展开成几十首，贴之前就该知道
function musicKind(url) {
  let x;
  try { x = new URL(url); } catch (e) { return null; }
  const h = x.hostname.toLowerCase();
  if (!/(^|\.)music\.163\.com$|(^|\.)y\.qq\.com$|(^|\.)kugou\.com$/.test(h)) return null;
  const s = (x.pathname + x.search + x.hash).toLowerCase();
  if (/playlist|playsquare|albumdetail|\/album|disstid/.test(s)) return "歌单";
  return "单曲";
}

function renderDetected(urls) {
  const box = $("#detected");
  box.innerHTML = "";
  if (!urls || !urls.length) {
    // 空着就空着：粘贴框里已经写了「粘贴链接，自动开始下载」，再补一句 Ctrl+V 是废话
    const typed = ((typeof input !== "undefined" && input.value) || "").trim();
    if (!typed) return;
    const el = document.createElement("span");
    el.className = "ghost";
    el.textContent = "没有链接 · 回车直接搜这个名字";
    box.appendChild(el);
    return;
  }
  const count = {};
  urls.forEach((u) => {
    const mk = musicKind(u);
    const n = mk ? `${platformOf(u) || "音乐"} · ${mk}` : (platformOf(u) || "未知");
    count[n] = (count[n] || 0) + 1;
  });
  Object.keys(count).forEach((n) => {
    const el = document.createElement("span");
    el.className = n === "未知" ? "pill dim" : "pill";
    el.textContent = count[n] > 1 ? `${n} ×${count[n]}` : n;
    box.appendChild(el);
  });
  const el = document.createElement("span");
  el.className = "pill total";
  el.textContent = `共 ${urls.length} 条`;
  box.appendChild(el);
  const home = urls.find(isCreatorHome);
  if (home) {
    const addJump = () => {
      const hg = isHongguoUrl(home);
      const jump = document.createElement("span");
      jump.className = "pill quick";
      jump.textContent = hg ? "展开全部剧集 →" : "展开主页全部作品 →";
      jump.title = hg ? "切到「合集 / 主页」，列出这部剧的全部分集供勾选"
        : "切到「合集 / 主页」，列出这个号的全部作品供勾选";
      jump.onclick = () => openCreatorHome(home);
      box.appendChild(jump);
    };
    if (isShortLink(home)) {
      // 分享短链分不清主页还是单条作品：问一次后端，是主页才给「展开全部作品」，
      // 单条作品就安静地走正常下载，别把只想下这一条的人带去主页
      const seq = (renderDetected.seq = (renderDetected.seq || 0) + 1);
      urlKind(home).then((k) => {
        if (seq !== renderDetected.seq || k !== "creator") return;
        addJump();
      });
    } else {
      addJump();
    }
  }
}

function isHongguoUrl(url) {
  try {
    const h = new URL(url).hostname.toLowerCase();
    return h === "hongguoduanju.com" || h.endsWith(".hongguoduanju.com")
      || h === "novelquickapp.com" || h.endsWith(".novelquickapp.com");
  } catch (e) { return false; }
}

/* 各家 App 的「分享」出来的短链：光看地址分不清是主页还是单条作品，
   要后端跟一次重定向才知道（v.douyin.com/NGbgfya/ 是主页，旁边的视频是另一串码） */
const SHORT_LINK_HOSTS = ["v.douyin.com", "v.kuaishou.com", "xhslink.com", "xhslink.cn", "b23.tv", "t.cn"];
function isShortLink(url) {
  try {
    const h = new URL(url).hostname.toLowerCase();
    return SHORT_LINK_HOSTS.some((d) => h === d || h.endsWith("." + d));
  } catch (e) { return false; }
}

/* 短链是主页/合集还是单条作品：问后端（它跟一次重定向）；问不到就当不知道 */
async function urlKind(url) {
  try {
    const r = await post("/api/url/resolve", { url });
    return r && r.ok ? (r.kind || "unknown") : "unknown";
  } catch (e) { return "unknown"; }
}

function isCreatorHome(url) {
  let u;
  try { u = new URL(url); } catch (e) { return false; }
  const h = u.hostname.toLowerCase(), p = u.pathname;
  if (h.endsWith("bilibili.com")) {
    return /^\/space\/\d+/.test(p) || /^\/\d+(?:\/video)?\/?$/.test(p)
      || /\/lists\/\d+/.test(p) || p.includes("/favlist");
  }
  if (h.endsWith("douyin.com")) {
    // v.douyin.com 是 App 分享短链（主页分享和作品分享都长这样）：先当候选，
    // 是否真的跳合集页由 submitBlocks 让后端跟一次重定向来定
    if (h === "v.douyin.com") return true;
    return /^\/user\/MS4wLjAB/.test(p);
  }
  if (h.endsWith("iesdouyin.com")) return /^\/(?:share\/)?user\/[^/]+/.test(p);
  if (h.endsWith("xiaohongshu.com")) return p.includes("/user/profile/");
  if (h.endsWith("youtube.com")) return /^\/(@|channel\/|c\/|playlist)/.test(p);
  if (h.endsWith("weibo.com")) return /^\/u\/\d+/.test(p);
  if (h.endsWith("hongguoduanju.com")) {
    return /^\/(?:player|detail)(?:\/|$)/.test(p) || /[?&](?:series_id|video_series_id)=/.test(u.search);
  }
  if (h.endsWith("novelquickapp.com")) return true;   // App 分享短链，服务端跟重定向
  return false;
}

function fmtSize(b) {
  if (!b) return "";
  if (b > 1048576) return (b / 1048576).toFixed(1) + " MB";
  return (b / 1024).toFixed(0) + " KB";
}

function fmtDur(s) {
  if (!s) return "";
  const m = Math.floor(s / 60);
  const r = s % 60;
  // 整分钟就别写成「6分0秒」了
  return m ? (r ? `${m}分${r}秒` : `${m}分`) : `${r}秒`;
}

/* 剩余时间：下载器里只认「还剩多久」，不认「已经下了多久」。
   一小时以上才写时，免得 03:14 被误读成 3 分 14 秒。 */
function fmtEta(sec) {
  if (!isFinite(sec) || sec <= 0) return "";
  const s = Math.round(sec);
  if (s < 1) return "不到 1 秒";
  if (s < 60) return `${s} 秒`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m} 分 ${String(s % 60).padStart(2, "0")} 秒`;
  return `${Math.floor(m / 60)} 时 ${String(m % 60).padStart(2, "0")} 分`;
}

function esc(s) {
  return String(s || "").replace(/[&<>"]/g, (c) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]
  ));
}

const STATUS_TEXT = {
  queued: "排队中",
  running: "下载中",
  paused: "已暂停",
  done: "已完成",
  error: "失败",
  canceled: "已取消",
};

const ICON_ALIAS = {
  weixin: "wechatchannels",
  music_netease: "netease",
  music_qqmusic: "qqmusic",
};

/* 账号面板两列布局下每列只有半屏宽，长平台名会把后面的登录账号挤没。
   这里只改显示名，不动数据源——历史记录和文件名还用完整名。 */
// 腾讯元宝不是要多下一个平台，它就是视频号的登录入口——名字后标出来，
    // 不然用户找「视频号」根本不知道要登元宝。
const ACCT_SHORT_NAME = { music_netease: "网易云", yuanbao: "腾讯元宝（视频号）" };
function acctName(s) {
  return ACCT_SHORT_NAME[s && s.id] || (s && s.name) || "";
}

/* 平台图标：品牌色矢量图形，加载失败也不影响布局 */
function iconHTML(pid) {
  const platform = (pid || "").replace(/^netdisk:/, "");
  const key = ICON_ALIAS[platform] || platform || "unknown";
  const fallback = (pid || "").startsWith("netdisk:") ? "netdisk" : "unknown";
  const ic = (typeof ICONS !== "undefined" && (Object.hasOwn(ICONS, key) ? ICONS[key] : ICONS[fallback])) || null;
  if (!ic) return `<span class="fav"><span class="sr">${esc(pid || "")}</span></span>`;
  if (ic.img) {
    return `<span class="fav" style="color:${ic.c}">`
      + `<img class="fav-img" src="${ic.img}" alt="" aria-hidden="true" draggable="false"></span>`;
  }
  return `<span class="fav" style="color:${ic.c}">`
    + `<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">${ic.svg}</svg></span>`;
}

function makeCard(t) {
  const el = document.createElement("div");
  el.className = "task";
  el.dataset.id = t.id;
  el.innerHTML = `
    <div class="thumb">${iconHTML(t.platform)}</div>
    <div class="body">
      <div class="row1">
        <span class="ptag">${esc(t.platform_name)}</span>
        <span class="title"></span>
      </div>
      <div class="meta"></div>
      <div class="bar"><i></i></div>
      <div class="status"><span class="txt"></span></div>
    </div>
    <div class="acts">
      <button class="open" title="打开所在文件夹">打开</button>
      <button class="extract_audio" title="把这个视频的音轨提取成 mp3（原视频保留）" hidden>提取音频</button>
      <button class="fix" hidden></button>
      <button class="pause" title="暂停这条下载；已下到的进度会保留，之后可以继续下" hidden>暂停</button>
      <button class="retry" title="重试">重试</button>
      <button class="cancel" title="取消">取消</button>
      <span class="more-wrap">
        <button class="more" title="更多操作" aria-label="更多操作" aria-haspopup="menu" aria-expanded="false">⋯</button>
        <span class="more-pop" role="menu" hidden>
          <button class="diagnose" role="menuitem" title="复制诊断信息给开发者" hidden>复制诊断信息</button>
        </span>
      </span>
    </div>
    <div class="gallery"></div>`;
  el.querySelector(".open").onclick = () => post("/api/open", { id: t.id }).then((r) => {
    if (!r.ok) toast(r.error || "文件还没下载好");
  });
  el.querySelector(".extract_audio").onclick = async (ev) => {
    const btn = ev.currentTarget;
    if (btn.dataset.busy) return;
    btn.dataset.busy = "1";
    btn.disabled = true;
    btn.textContent = "提取中…";
    try {
      const r = await post("/api/extract_audio", { id: t.id });
      if (r.ok) {
        const name = String(r.path || "").split(/[\\/]/).pop();
        toast(r.existed ? `之前已经提取过：${name}` : `已提取音频：${name}`);
      } else {
        toast(r.error || "提取音频失败");
      }
    } catch (e) {
      toast("连不上下载器，稍后再试");
    } finally {
      btn.dataset.busy = "";
      btn.disabled = false;
      btn.textContent = "提取音频";
    }
  };
  el.querySelector(".retry").onclick = async (ev) => {
    const btn = ev.currentTarget;
    btn.disabled = true;
    try {
      const r = await post("/api/retry", { id: t.id });
      if (!r.ok) toast(r.error || "这条任务暂时不能重试");
      await poll();
    } catch (e) { toast("连不上下载器，稍后再试"); }
    finally { btn.disabled = false; }
  };
  el.querySelector(".pause").onclick = async () => {
    try {
      const r = await post("/api/pause", { id: t.id });
      if (!r.ok) toast(r.error || "这条任务现在暂停不了");
      await poll();
    } catch (e) { toast("连不上下载器，稍后再试"); }
  };
  el.querySelector(".cancel").onclick = async () => {
    try { await post("/api/cancel", { id: t.id }); await poll(); }
    catch (e) { toast("连不上下载器，稍后再试"); }
  };
  const moreBtn = el.querySelector(".more");
  const morePop = el.querySelector(".more-pop");
  if (moreBtn && morePop) {
    moreBtn.onclick = (ev) => {
      ev.stopPropagation();
      const open = morePop.hidden;
      closePopMenus();
      morePop.hidden = !open;
      moreBtn.setAttribute("aria-expanded", String(open));
    };
    morePop.onclick = (ev) => ev.stopPropagation();
  }
  return el;
}

const FIX_LABELS = { login: "去登录", bad_link: "换链接", directory: "改下载位置" };

/* 所有「⋯」小菜单共用：点别处 / 再点开另一个时收掉 */
function closePopMenus(except) {
  document.querySelectorAll(".more-pop").forEach((p) => {
    if (p === except) return;
    p.hidden = true;
    const wrap = p.parentElement;
    const btn = wrap && wrap.querySelector(".more, .more-btn");
    if (btn) btn.setAttribute("aria-expanded", "false");
  });
}

function focusLinkBox() {
  applyTab("video", true);
  input.scrollIntoView({ block: "nearest" });
  input.focus();
}

async function copyTaskDiagnosis(t) {
  const word = (s) => /^[a-z0-9:_-]{1,40}$/i.test(s || "") ? s : "unknown";
  const ver = /^\d+(?:\.\d+){1,3}$/.test(appVersion) ? appVersion : "未知";
  const phase = /收尾|合并|转码/.test(t.failure_stage) ? "收尾" :
    /下载|取链|转存/.test(t.failure_stage) ? "下载" : "准备或解析";
  const text = `音视频下载器 ${ver}\n平台：${word(t.platform)}\n阶段：${phase}\n错误分类：${word(t.error_code)}`;
  try { await navigator.clipboard.writeText(text); toast("已复制诊断信息"); }
  catch (e) { toast("没能写入剪贴板，请检查浏览器权限"); }
}

/* 后端有些错误是「人话（原始异常）」的格式，卡片上只留人话，原始信息塞进 tooltip */
function stripParen(s) {
  const m = (s || "").match(/^(.*)（([\s\S]+)）$/);
  if (m && m[1].trim().length >= 6) return [m[1].trim(), m[2].trim()];
  return [(s || "").trim(), ""];
}

/* 失败时往往没解析出标题，用「域名/path」顶替，总比两个字「失败」有信息 */
function shortUrl(u) {
  try {
    const x = new URL(u);
    if (x.hostname.indexOf("127.0.0.1") === 0) return u;
    let p = x.pathname;
    try { p = decodeURIComponent(p); } catch (e) {}
    p = p.replace(/\/+$/, "");
    if (p.length > 34) p = p.slice(0, 34) + "…";
    return x.hostname.replace(/^www\./, "") + p;
  } catch (e) {
    return u || "";
  }
}

/* 速度曲线：只给正在下的那条画，一眼看出「还在跑」还是「掉到 0 了」。
   采样放内存里，任务结束就丢，不占空间也不进历史记录。 */
const speedHist = new Map();

function drawSpark(el, t) {
  const st = el.querySelector(".status");
  if (!st) return;
  const busy = t.status === "running" && t.speed > 0 &&
    !/处理|合并|整理|收尾/.test(t.stage || "");
  let h = speedHist.get(t.id);
  if (!busy) {
    speedHist.delete(t.id);
  } else {
    const now = Date.now();
    if (!h) { h = { at: 0, v: [] }; speedHist.set(t.id, h); }
    if (now - h.at >= 380) {
      h.at = now;
      h.v.push(t.speed);
      if (h.v.length > 26) h.v.shift();
    }
  }
  let sp = st.querySelector(".spark");
  if (!busy || !h || h.v.length < 5) {
    if (sp) sp.remove();
    return;
  }
  if (!sp) {
    sp = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    sp.setAttribute("class", "spark");
    sp.setAttribute("viewBox", "0 0 52 14");
    sp.setAttribute("aria-hidden", "true");
    st.appendChild(sp);
  }
  const v = h.v;
  const max = Math.max.apply(null, v) || 1;
  const step = 52 / Math.max(1, v.length - 1);
  const d = v.map((x, i) =>
    `${i ? "L" : "M"}${(i * step).toFixed(1)} ${(13 - (x / max) * 12).toFixed(1)}`).join(" ");
  sp.innerHTML = `<path d="${d}"/>`;
}

function updateCard(el, t) {
  el.hidden = !passFilter(t);
  el.classList.toggle("done", t.status === "done");
  el.classList.toggle("partial", t.status === "partial");
  el.classList.toggle("running", t.status === "running" || t.status === "queued");
  el.classList.toggle("paused", t.status === "paused");
  el.classList.toggle("canceled", t.status === "canceled");
  el.classList.toggle("error", t.status === "error");

  const openable = t.status === "done" || t.status === "partial";
  const title = el.querySelector(".title");
  const text = t.title || (t.status === "error" ? shortUrl(t.url) : (t.stage || t.url));
  if (title.textContent !== text) title.textContent = text;
  title.title = openable ? "点开所在文件夹" : (t.title || t.url);
  title.onclick = openable
    ? () => post("/api/open", { id: t.id }).then((r) => {
        if (!r.ok) toast(r.error || "文件还没下载好");
      })
    : null;

  const meta = [];
  if (t.author) meta.push(t.author);
  if (t.duration) meta.push(fmtDur(t.duration));
  if (t.kind === "images" && t.count) meta.push(`图集 ${t.count} 张`);
  // 标题本身就是「域名/path」时，下面再写一遍域名纯属重复
  if (t.url && t.title) {
    try { meta.push(new URL(t.url).hostname.replace(/^www\./, "")); } catch (e) {}
  }
  const mt = meta.join(" · ");
  const metaEl = el.querySelector(".meta");
  if (metaEl.textContent !== mt) metaEl.textContent = mt;

  const bar = el.querySelector(".bar i");
  const pct = t.percent || 0;
  bar.style.width = pct + "%";
  if (t.status === "done") bar.style.width = "100%";
  // 字节下完、正在合并 / 收尾：别再挂个不动的「100.0%」像卡死，
  // 只留一句在做什么，进度条换成流动状态。
  const wrapping = t.status === "running" &&
    (pct >= 99.5 || /处理|合并|整理|收尾/.test(t.stage || ""));
  bar.parentElement.classList.toggle("wrapping", wrapping);

  const st = el.querySelector(".status");
  let line = "";
  if (t.status === "error") {
    // 后端已经翻成人话的（err_title/err_tip）优先，认不出来的才剥括号、显示原始异常
    let head = t.err_title || "";
    let detail = t.error || "";
    const tip = t.err_tip || "";
    if (!head) {
      const cut = stripParen(detail);
      head = cut[0] || "失败";
      detail = cut[1] || "";
    }
    const full = (tip ? "建议：" + tip + "\n\n" : "")
      + (detail ? (detail === head ? "" : "详情：" + detail) : "");
    line = `<span class="err-msg" title="${esc(full || head)}">${esc(head)}`
      + (tip ? `<em>${esc(tip)}</em>` : "") + "</span>";
  } else if (t.status === "paused") {
    line = `${esc(t.stage || "已暂停")}${t.percent ? " · " + t.percent.toFixed(1) + "%" : ""}`
      + (t.size ? ` · ${fmtSize(t.size)}` : "");
  } else if (t.status === "canceled") {
    line = "已取消";
  } else if (openable) {
    const failed = t.kind === "files" ? (t.images || []).filter((f) => f.error).length : 0;
    line = t.status === "partial" ? `部分完成 · 已下 ${t.count - failed} 个 · ${failed} 个失败` :
      `${esc(t.stage || "已完成")}${t.size ? " · " + fmtSize(t.size) : ""}`;
  } else {
    line = `${esc(t.stage || STATUS_TEXT[t.status])}${t.percent && !wrapping ? " " + t.percent.toFixed(1) + "%" : ""}`;
    if (t.speed && !wrapping) line += ` · ${t.speed.toFixed(1)} MB/s`;
    // 有速度有总量就能算还剩多久——这是用户真正在等的那件事
    if (t.speed && t.size && pct > 0 && pct < 100 && !wrapping) {
      const eta = fmtEta((t.size * (1 - pct / 100)) / (t.speed * 1048576));
      if (eta) line += ` · 剩 ${eta}`;
    }
    if (t.size) line += ` · ${fmtSize(t.size)}`;
  }
  if (st.innerHTML !== line) st.innerHTML = line;
  drawSpark(el, t);

  const failed = t.status === "error";
  const fix = el.querySelector(".fix");
  const label = failed && FIX_LABELS[t.error_code];
  fix.hidden = !label;
  if (label) {
    fix.textContent = label;
    fix.onclick = () => {
      if (t.error_code === "login") openAcct(siteIdOf(t.platform));
      else if (t.error_code === "directory") { openDrawer(); $("#cfgOut").focus(); }
      else focusLinkBox();
    };
  }
  const diagnosis = el.querySelector(".diagnose");
  diagnosis.hidden = !failed;
  diagnosis.onclick = failed ? () => copyTaskDiagnosis(t) : null;
  const pause = el.querySelector(".pause");
  pause.hidden = !(t.can_pause !== false && (t.status === "queued" || t.status === "running"));
  const retry = el.querySelector(".retry");
  const canRetry = (failed && t.error_code !== "bad_link")
    || t.status === "canceled" || t.status === "paused";
  retry.style.display = canRetry ? "" : "none";
  retry.textContent = (t.error_code === "interrupted" || t.status === "paused") ? "继续下载" : "重试";
  retry.title = retry.textContent;
  el.querySelector(".cancel").style.display =
    t.can_cancel !== false && (t.status === "queued" || t.status === "running" || t.status === "paused") ? "" : "none";
  el.querySelector(".open").style.display = openable ? "" : "none";
  const audioSrc = /\.(mp4|mov|mkv|webm|ts|flv|m4v|avi|wmv|mpg|mpeg|3gp|m2ts|f4v|m4a|aac|wav|flac|ogg|opus|wma)$/i;
  const extractBtn = el.querySelector(".extract_audio");
  extractBtn.hidden = !(openable && t.filepath && audioSrc.test(t.filepath));
  const moreBtn = el.querySelector(".acts .more");
  const morePop = el.querySelector(".acts .more-pop");
  const hasMore = failed;
  if (moreBtn) moreBtn.hidden = !hasMore;
  if (!hasMore && morePop) morePop.hidden = true;

  const fav = el.querySelector(".fav");
  // 图集没有封面，就拿第一张当缩略图
  const cover = t.thumb ||
    (t.kind === "images" && t.count ? "/api/img?t=" + encodeURIComponent(t.id) + "&i=0" : "");
  if (cover) {
    const th = el.querySelector(".thumb");
    if (th.dataset.src !== cover) {
      th.dataset.src = cover;
      const img = new Image();
      img.onload = () => {
        th.style.backgroundImage = `url("${cover}")`;
        if (fav) fav.style.display = "none";   // 有真实封面就盖住图标
      };
      img.src = cover;
    }
  }

  updateGallery(el, t);
}

/* ---------- 图集：缩略图网格 / 勾选 / 打包 ---------- */
const selMap = new Map();     // taskId -> Set(index)

function getSel(id) {
  let s = selMap.get(id);
  if (!s) { s = new Set(); selMap.set(id, s); }
  return s;
}

function updateGallery(el, t) {
  const box = el.querySelector(".gallery");
  if (!box) return;
  const imgs = (t.kind === "images" && t.images) ? t.images : [];
  if (!imgs.length) {
    if (box.dataset.sig) {
      box.dataset.sig = "";
      box.innerHTML = "";
      box.classList.remove("on");
    }
    return;
  }
  const sig = t.id + "|" + imgs.length;
  if (box.dataset.sig !== sig) {
    box.dataset.sig = sig;
    buildGallery(el, box, t, imgs);
    box.classList.add("on");
  }
  syncSel(el, t, imgs.length);
}

function buildGallery(el, box, t, imgs) {
  box.innerHTML = "";
  const grid = document.createElement("div");
  grid.className = "grid";

  imgs.forEach((im, i) => {
    const cell = document.createElement("div");
    cell.className = "cell";
    cell.dataset.i = i;

    const img = document.createElement("img");
    img.loading = "lazy";
    img.alt = "";
    img.src = "/api/img?t=" + encodeURIComponent(t.id) + "&i=" + i;

    const tick = document.createElement("span");
    tick.className = "tick";

    const save = document.createElement("button");
    save.className = "cell-save";
    save.title = "保存这一张到下载位置";
    save.textContent = "↓";
    save.onclick = (ev) => {
      ev.stopPropagation();
      save.textContent = "…";
      post("/api/img/save", { id: t.id, i }).then((r) => {
        save.textContent = "↓";
        toast(r.ok ? "已保存 " + r.path.split(/[\\/]/).pop() : (r.error || "保存失败"));
      }).catch(() => { save.textContent = "↓"; });
    };

    cell.onclick = () => {
      const s = getSel(t.id);
      if (s.has(i)) s.delete(i); else s.add(i);
      syncSel(el, t, imgs.length);
    };

    cell.appendChild(img);
    cell.appendChild(tick);
    cell.appendChild(save);
    grid.appendChild(cell);
  });
  box.appendChild(grid);

  const tools = document.createElement("div");
  tools.className = "gtools";
  tools.innerHTML =
    '<button class="g-all">全选</button>' +
    '<button class="g-inv">反选</button>' +
    '<button class="g-zip">打包选中</button>' +
    '<button class="g-zipall">全部 ZIP</button>' +
    '<span class="g-tip"></span>';
  box.appendChild(tools);

  tools.querySelector(".g-all").onclick = () => {
    const s = getSel(t.id);
    imgs.forEach((_, i) => s.add(i));
    syncSel(el, t, imgs.length);
  };

  tools.querySelector(".g-inv").onclick = () => {
    const old = getSel(t.id);
    const s = new Set();
    imgs.forEach((_, i) => { if (!old.has(i)) s.add(i); });
    selMap.set(t.id, s);
    syncSel(el, t, imgs.length);
  };

  const doZip = async (btn, items, label) => {
    btn.disabled = true;
    btn.textContent = "打包中…";
    try {
      const r = await post("/api/zip", { id: t.id, items });
      if (r.ok) {
        toast("已打包 " + r.count + " 张：" + r.path.split(/[\\/]/).pop());
      } else {
        toast(r.error || "打包失败");
      }
    } catch (e) {
      toast("打包失败");
    }
    btn.disabled = false;
    btn.textContent = label;
  };

  tools.querySelector(".g-zip").onclick = (ev) => {
    const s = getSel(t.id);
    if (!s.size) { toast("先点几张图选中，再打包"); return; }
    doZip(ev.target, Array.from(s).sort((a, b) => a - b), "打包选中");
  };

  tools.querySelector(".g-zipall").onclick = (ev) => {
    doZip(ev.target, [], "全部 ZIP");
  };
}

function syncSel(el, t, n) {
  const s = getSel(t.id);
  el.querySelectorAll(".cell").forEach((c) => {
    c.classList.toggle("sel", s.has(Number(c.dataset.i)));
  });
  const zip = el.querySelector(".g-zip");
  if (zip) {
    zip.textContent = s.size ? "打包选中 (" + s.size + ")" : "打包选中";
    zip.classList.toggle("primary", s.size > 0);
  }
  const tip = el.querySelector(".g-tip");
  if (tip) tip.textContent = n + " 张 · 点图勾选，↓ 存单张";
}

/* ---------- 任务筛选：全部 / 进行中 / 失败 / 已完成 ---------- */
let taskFilter = localStorage.getItem("taskFilter") || "all";

function passFilter(t) {
  if (taskFilter === "all") return true;
  if (taskFilter === "live") return t.status === "queued" || t.status === "running" || t.status === "paused";
  return t.status === taskFilter;
}

function setFilter(f) {
  taskFilter = f;
  localStorage.setItem("taskFilter", f);
  document.querySelectorAll("#filters .flt").forEach((b) => {
    const active = b.dataset.f === f;
    b.classList.toggle("on", active);
    b.setAttribute("aria-pressed", String(active));
  });
  refreshLast();
}

function renderStats(tasks) {
  const c = { all: tasks.length, live: 0, paused: 0, done: 0, partial: 0, error: 0 };
  tasks.forEach((t) => {
    if (t.status === "queued" || t.status === "running") c.live++;
    else if (t.status === "paused") c.paused++;
    else if (c[t.status] !== undefined) c[t.status]++;
  });
  const ca = $("#cancelAll");
  const cb = $("#clearBtn");
  const lhRight = document.querySelector(".list-head .lh-right");
  const filters = $("#filters");
  if (lhRight) lhRight.style.display = tasks.length ? "" : "none";
  if (filters) filters.hidden = !tasks.length;
  const canCancel = tasks.some((t) => (t.status === "queued" || t.status === "running") && t.can_cancel !== false);
  if (ca) {
    // 「取消进行中」藏在「⋯」里：点一下变「再点一次确认」，免得手滑把进度丢了
    ca.hidden = false;
    if (ca.dataset.armed !== "1") ca.textContent = "取消进行中";
    ca.disabled = !canCancel;
  }
  const pa = $("#pauseAll");
  if (pa) {
    pa.hidden = false;
    pa.disabled = !tasks.some((t) => (t.status === "queued" || t.status === "running")
      && t.can_pause !== false && t.can_cancel !== false);
  }
  const ra = $("#resumeAll");
  const resumable = tasks.filter((t) => t.status === "paused"
    || (t.status === "error" && t.error_code === "interrupted")).length;
  if (ra) {
    ra.hidden = resumable === 0;
    ra.textContent = `继续全部 ${resumable}`;
  }
  if (cb) {
    // 只收「已结束」的记录，正在跑的和暂停的不动。在「失败」档里就专管失败那一堆，
    // 全下完了、失败堆成山的时候不用先切回「全部」才能清。
    const ended = tasks.filter((t) => ["done", "partial", "canceled", "error"].includes(t.status));
    const failed = tasks.filter((t) => t.status === "error");
    const onlyErr = taskFilter === "error";
    cb.hidden = !(taskFilter === "all" || onlyErr);
    if (cb.dataset.armed !== "1") cb.textContent = onlyErr ? "清空失败记录" : "清空已结束";
    cb.disabled = !(onlyErr ? failed.length : ended.length);
  }
  const rf = $("#retryFailed");
  if (rf) {
    const retryable = tasks.filter((t) => t.status === "error" && t.error_code !== "bad_link"
      && t.error_code !== "interrupted").length;
    rf.hidden = retryable === 0 || (taskFilter !== "all" && taskFilter !== "error");
    rf.textContent = `重试失败 ${retryable}`;
    rf.disabled = !retryable;
  }
  // 「更多」菜单里一个能点的都没有时，整个「⋯」也收起来
  const tm = $("#taskMore");
  if (tm) {
    const any = canCancel || (rf && !rf.hidden) || (cb && !cb.hidden && !cb.disabled);
    tm.hidden = !any;
    if (!any) { const pop = $("#taskMorePop"); if (pop) pop.hidden = true; }
  }

  document.querySelectorAll("#filters .flt").forEach((b) => {
    const n = b.dataset.f === "live" ? c.live + c.paused : (c[b.dataset.f] || 0);
    if (b.dataset.f === "partial") b.hidden = n === 0 && taskFilter !== "partial";
    b.dataset.n = String(n);
    b.classList.toggle("zero", n === 0);
  });

  syncTitle(tasks, c);
}

/* ---------- 窗口标题：窗口最小化时，这是唯一能看到的进度 ---------- */
let liveBefore = 0;

function syncTitle(tasks, c) {
  let t = "音视频下载器";
  if (c.live > 0) {
    t = `↓ ${c.done}/${c.done + c.live} · 音视频下载器`;
  } else if (c.paused > 0) {
    t = `已暂停 ${c.paused} · 音视频下载器`;
  } else if (c.error || c.partial) {
    const status = [c.error && `${c.error} 项失败`, c.partial && `${c.partial} 项部分完成`].filter(Boolean);
    t = `${status.join(" · ")} · 音视频下载器`;
  } else if (liveBefore > 0 && c.done) {
    // 刚刚全部跑完，闪一下「完成」，免得用户一直盯着等
    t = `✓ ${c.done} 项已完成`;
    clearTimeout(syncTitle._t);
    syncTitle._t = setTimeout(() => { document.title = "音视频下载器"; }, 5000);
    notifyDone(c.done);
  }
  liveBefore = c.live;
  if (document.title !== t) document.title = t;
}

/* 下完了主动说一声，并给一步到文件夹的入口。
   Electron 壳里走自绘通知卡片：浏览器 Notification 会被 Windows 标成
   electron.app.Electron，名字和样式都跟软件不搭；浏览器模式仍留页内提示。 */
function notifyDone(n) {
  const shell = new URLSearchParams(location.search).get("shell");
  if (shell === "electron" && window.appControls && typeof window.appControls.notifyDone === "function") {
    try { window.appControls.notifyDone(n, (cfg && cfg.out_dir) || ""); return; } catch (e) {}
  }
  toast(`${n} 项已完成`, 5600, {
    label: "打开文件夹",
    fn: () => { openOutDir(); },
  });
}

let lastTasks = [];

function render(tasks) {
  lastTasks = tasks;
  const box = $("#tasks");
  renderStats(tasks);

  if (!tasks.length) {
    const blk = $("#tasksBlock");
    if (blk) blk.hidden = true;      // 没任务就整块收起来，不留空白也不带出滚动条
    if (box) box.innerHTML = "";
    selMap.clear();
    syncMusicRows(tasks);
    renderIdleTip();
    return;
  }
  const blk = $("#tasksBlock");
  if (blk) blk.hidden = false;
  renderIdleTip();

  const ids = new Set(tasks.map((t) => t.id));
  box.querySelectorAll(".task").forEach((el) => {
    if (!ids.has(el.dataset.id)) el.remove();
  });
  for (const k of selMap.keys()) if (!ids.has(k)) selMap.delete(k);

  tasks.forEach((t, i) => {
    let el = box.querySelector(`.task[data-id="${t.id}"]`);
    if (!el) {
      el = makeCard(t);
      const ref = box.children[i];
      if (ref) box.insertBefore(el, ref);
      else box.appendChild(el);
    }
    updateCard(el, t);
  });

  // 筛到一条都不剩时，给个提示，免得看起来像卡了
  const shown = tasks.filter(passFilter).length;
  if (!shown) {
    let tip = box.querySelector(".filtered-out");
    if (!tip) {
      tip = document.createElement("div");
      tip.className = "empty filtered-out";
      tip.innerHTML = '<span class="e-main">这个分类下没有任务</span>'
        + '<span class="e-sub">点「全部」看所有任务</span>';
      box.appendChild(tip);
    }
  } else {
    const tip = box.querySelector(".filtered-out");
    if (tip) tip.remove();
  }
  syncMusicRows(tasks);   // 搜索结果行里同步显示下载进度
}

function refreshLast() { if (lastTasks.length) render(lastTasks); }

/* 没任务时别留一整屏白：只留一个轻量的「下载位置」入口（带文件夹小图标），
   点开能改位置 / 设成默认。提示句不再堆在空状态里，输入框自己已经说清楚了。 */
function renderIdleTip() {
  const el = $("#idleTip");
  if (!el) return;
  const empty = !lastTasks.length;
  el.hidden = !empty;
  if (!empty) return;
  const dir = (typeof cfg !== "undefined" && cfg && cfg.out_dir) || "";
  if (!dir) { el.dataset.sig = ""; el.innerHTML = ""; return; }
  if (el.dataset.sig === dir) return;
  el.dataset.sig = dir;
  // 一个胶囊两段：左边点一下就打开文件夹（原顶栏「打开下载位置」并到这里），
  // 右边小齿轮才弹设置窗（改位置 / 默认此位置），不再占顶栏位置
  el.innerHTML = '<div class="idle-dir-pill">'
    + '<button type="button" id="idleDir" class="idle-dir" title="打开下载位置">'
    + '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor"'
    + ' stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    + '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>'
    + '</svg><span class="idle-dir-t">下载位置</span><span class="idle-dir-p">' + esc(dir) + '</span>'
    + '</button>'
    + '<button type="button" id="idleDirSet" class="idle-dir-set" title="下载位置设置：更改位置 / 默认此位置"'
    + ' aria-label="下载位置设置">'
    + '<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor"'
    + ' stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    + '<circle cx="12" cy="12" r="3"/>'
    + '<path d="M19.4 15a1.7 1.7 0 0 0 .3 1.9l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.9-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.9.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.9 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.9l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.9.3h.1a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.9-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.9v.1a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/>'
    + '</svg></button></div>';
  const b = $("#idleDir");
  if (b) b.onclick = openOutDir;
  const st = $("#idleDirSet");
  if (st) st.onclick = openDirPop;
}

/* 破坏性操作的两步确认：第一下把按钮改成「再点一次确认」，3 秒不点自动还原。
   不弹系统 confirm，风格统一，也不用怕点错把进度 / 记录清掉。 */
function armedClick(btn, label, fn, restore) {
  if (btn.dataset.armed === "1") {
    btn.dataset.armed = "";
    clearTimeout(btn._armT);
    if (restore) restore();
    return fn();
  }
  btn.dataset.armed = "1";
  btn.textContent = label;
  clearTimeout(btn._armT);
  btn._armT = setTimeout(() => {
    btn.dataset.armed = "";
    if (restore) restore();
  }, 3200);
}

document.querySelectorAll("#filters .flt").forEach((b) => {
  b.addEventListener("click", () => setFilter(b.dataset.f));
});

const taskMoreBtn = $("#taskMore");
if (taskMoreBtn) {
  taskMoreBtn.onclick = (ev) => {
    ev.stopPropagation();
    const pop = $("#taskMorePop");
    const open = pop.hidden;
    closePopMenus(pop);
    pop.hidden = !open;
    taskMoreBtn.setAttribute("aria-expanded", String(open));
  };
  const pop = $("#taskMorePop");
  if (pop) pop.onclick = (ev) => ev.stopPropagation();
}
document.addEventListener("click", () => closePopMenus());
document.addEventListener("keydown", (e) => { if (e.key === "Escape") closePopMenus(); });

if ($("#retryFailed")) {
  $("#retryFailed").onclick = async () => {
    const btn = $("#retryFailed");
    btn.disabled = true;
    try {
      const r = await post("/api/retry_failed", {});
      toast(r.count ? `已重新排队 ${r.count} 项` : "没有失败的");
      poll();
    } catch (e) {
      toast("连接失败");
    } finally {
      btn.disabled = false;
    }
  };
}

async function post(url, body) {
  const r = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body || {}),
  });
  return r.json();
}

let pollGap = 2500;
let appVersion = "";
let pollFails = 0;
let bgSynced = false;

async function poll() {
  try {
    const r = await fetch("/api/state");
    const d = await r.json();
    const tasks = d.tasks || [];
    pollFails = 0;
    applyMode(d.mode);
    render(tasks);
    cfg = d.config || {};
    renderIdleTip();          // 配置到了：空状态里把「下载位置」入口补上
    // 启动后把「常驻后台」同步给桌面壳（壳自己也会读 config.json，这里兜个底）
    if (!bgSynced && window.appControls && typeof window.appControls.setBackground === "function") {
      bgSynced = true;
      window.appControls.setBackground(!!cfg.background);
    }
    renderUpdateStatus(d.update);
    // 版本号先填本地的，别等联网检查时先闪一个「v—」
    if (d.version) {
      // 后台更新装完会重启服务，版本号跟着变；这时页面跑的还是旧 JS。
      // 悄悄刷一下把自己也换成新版——用户只会看到列表重新渲染了一遍。
      if (appVersion && d.version !== appVersion) {
        location.reload();
        return;
      }
      appVersion = d.version;
      const cv = $("#curVer");
      if (cv && (cv.textContent === "v—" || !cv.textContent)) cv.textContent = "v" + d.version;
    }
    renderSupport(d.platforms || []);
    // 有活在跑就勤快点，全闲着没必要每 0.8 秒问一次
    const busy = tasks.some((t) => t.status === "running" || t.status === "queued");
    pollGap = busy ? 800 : 2500;
  } catch (e) {
    // 服务已关闭 / 正在换新版：桌面壳里连断三次就把窗口接回（新服务起来后自动重连）
    pollGap = 2500;
    pollFails += 1;
    if (pollFails === 3 && window.appControls
        && typeof window.appControls.recover === "function") {
      try { window.appControls.recover(); } catch (e2) {}
    }
  }
}

/* ---------- 告诉服务端「人还在」 ---------- */
/* 自动更新靠这个挑时机：鼠标键盘动一下就报一笔（20 秒最多一次）。
   服务端拿它判断「已经多久没人碰了」，等安静下来再悄悄换新版。
   不这么做的话，服务端只能看 /api/state 轮询——那玩意儿两三秒一次，
   等于永远有人在用，更新就再也装不上了。 */
let touchAt = 0;
function reportTouch() {
  const now = Date.now();
  if (now - touchAt < 20000) return;
  touchAt = now;
  // 用 GET：纯粹是「我还在」的一次举手，没有副作用。
  // 响应体一定要读掉（r.text()），否则 Chrome 让这条请求一直挂在「未完成」，
  // 页面的 networkidle 永远等不到，测试和预加载都会卡在这儿。
  fetch("/api/touch?t=" + now, { cache: "no-store" })
    .then((r) => r.text())
    .catch(() => {});
}
["pointerdown", "keydown", "wheel", "mousemove"].forEach((ev) =>
  window.addEventListener(ev, reportTouch, { passive: true }));
reportTouch();

/* ---------- 独立窗口模式：关窗即退出软件 ---------- */
let modeDone = false;
function applyMode(mode) {
  if (modeDone) return;
  modeDone = true;
  if (mode !== "app") return;
  document.body.classList.add("app-mode");
  // 右上角不再放「退出」——关窗本来就会退出，那个按钮只是"没退干净"时的兜底，
  // 放到设置抽屉最下面，不占地方
  const g = $("#quitGrp");
  if (g) g.hidden = false;
  // 告诉服务端"页面已经加载好了"，用于区分刷新和关窗
  post("/api/alive", {}).catch(() => {});
  // 关掉窗口 -> 服务一起退出
  window.addEventListener("pagehide", () => {
    try { navigator.sendBeacon("/api/quit"); } catch (e) {}
  });
}

/* 支持哪些站：收在设置页最下面，小字四列，不占主页面。
   只列真能下的 —— 视频号要导入腾讯元宝 Cookie 才解锁，标为「要登录」；明确不支持的才不画饼。 */
const PLAT_LEVEL_TIP = {
  cookie: "要登录一下才能下",
  experimental: "能下，个别链接可能失败",
};
const PLAT_ORDER = ["douyin", "bilibili", "xiaohongshu", "kuaishou", "weibo",
  "ixigua", "weixin", "hongguo", "netdisk", "youtube", "twitter", "tiktok", "instagram", "netease", "qqmusic", "suno"];

function renderSupport(list) {
  if (supportRendered) return;
  supportRendered = true;
  const box = $("#support"), wrap = $("#supBox");
  if (!box) return;
  const rank = (p) => {
    const i = PLAT_ORDER.indexOf(p.id);
    return i < 0 ? PLAT_ORDER.length : i;
  };
  // 直接平铺列全（设置这一行本来放得下，不再折叠）；同名 / 同 id 的只留一条，避免重复
  const seenName = Object.create(null), seenId = Object.create(null);
  const sorted = (list || []).filter((p) => {
    if (!p || p.level === "unsupported" || p.level === "needs-api") return false;
    const nm = String(p.name || "").trim();
    const id = String(p.id || "").trim();
    if (!nm || (id && seenId[id]) || seenName[nm]) return false;
    if (id) seenId[id] = true;
    seenName[nm] = true;
    return true;
  }).sort((a, b) => rank(a) - rank(b));

  box.textContent = "";
  sorted.forEach((p, i) => {
    // 顿点粘在前一个名字后面（前面不断行），换行时才不会出现「· YouTube」这种断头
    const el = document.createElement("span");
    el.className = "pl-item";
    el.textContent = p.name + (i < sorted.length - 1 ? "\u00a0· " : "");
    el.title = p.id === "weixin"
      ? "要登录一下才能下（在「账号」面板登「腾讯元宝（视频号）」）"
      : (PLAT_LEVEL_TIP[p.level] || "粘链接就能下");
    box.appendChild(el);
  });
  box.hidden = false;
  if (wrap) wrap.hidden = !sorted.length;
}

/* ---------- 提交：一次粘贴 = 一批 ---------- */
let inflight = 0;

/* 境外站没开梯子：先说一句，别让用户干等着看失败。一次会话只提醒一次 */
let overseasWarned = false;
async function warnOverseas(urls) {
  if (overseasWarned || !hitsOverseas(urls)) return;
  try {
    const d = await (await fetch("/api/net")).json();
    if (d && d.overseas === false) {
      overseasWarned = true;
      toast("这几个站在境外，得先开梯子（VPN）才能下", 5600);
    }
  } catch (e) { /* 服务没应答就算了，下载失败时也会说清楚 */ }
}

async function submitBlocks(blocks, localUrls) {
  // 贴的是创作者主页 / 合集链接：直接切到「合集 / 主页」列作品，别报「不是单个视频」
  const pasted = (blocks || []).flatMap((b) => urlsIn(b.text || ""));
  if (pasted.length === 1) {
    const one = pasted[0];
    if (isShortLink(one)) {
      // App 分享短链先跟一次重定向：是主页就跳合集页，是单条作品就照常进下载队列
      if (await urlKind(one) === "creator") { openCreatorHome(one); return; }
    } else if (isCreatorHome(one)) {
      openCreatorHome(one);
      return;
    }
  }
  // 请求正忙时保留手动粘贴的内容，下次可以直接提交。
  if (inflight > 0) {
    if (localUrls && localUrls.length) restoreLinkDraft(blocks);
    return;
  }
  inflight++;
  $("#submit").disabled = true;
  try {
    let taskDir = "";
    if (cfg && cfg.out_dir_ask) {
      taskDir = await openPicker(null, "");
      if (!taskDir) { restoreLinkDraft(blocks); toast("没选位置，这次先不下", 3200); return; }
    }
    const r = await post("/api/add", { blocks, out_dir: taskDir });
    const added = r.added || [];
    const skipped = r.skipped || [];
    // 正在看「失败」列表时新任务加进来会看不见，先切回「全部」
    if (added.length && taskFilter !== "all") setFilter("all");
    if (added.length) {
      if (added.length === 1) {
        toast(`已加入 · ${added[0].platform_name}`);
      } else {
        toast(`已加入 ${added.length} 条`);
      }
    }
    if (skipped.length) {
      const first = skipped[0];
      const msg = skipped.length === 1
        ? `跳过：${first.reason}`
        : `跳过 ${skipped.length} 条（${first.reason}）`;
      setTimeout(() => toast(msg, 3800), added.length ? 1000 : 0);
    }
    if (!added.length && !skipped.length) toast("没认出链接");
    warnOverseas(localUrls);      // 不挡下载：只是提前打个招呼
    poll();
  } catch (e) {
    if (localUrls && localUrls.length) restoreLinkDraft(blocks);
    toast(localUrls && localUrls.length ? "没能提交下载，链接还在输入框里，可以再试" : "没能提交下载，稍后再试");
  } finally {
    inflight--;
    $("#submit").disabled = inflight > 0;
  }
}

function restoreLinkDraft(blocks) {
  const draft = blocks.map((b) => b.text).filter(Boolean).join("\n");
  if (draft && !input.value.includes(draft)) {
    input.value = [input.value, draft].filter(Boolean).join("\n");
    autoGrow();
    renderDetected(urlsIn(input.value));
  }
}

function flashComposer() {
  const c = $("#composer");
  c.classList.remove("pulse");
  void c.offsetWidth;
  c.classList.add("pulse");
  setTimeout(() => c.classList.remove("pulse"), 620);
}

async function submitBox() {
  const text = $("#input").value.trim();
  if (!text) { toast("贴个链接，或者打名字搜歌 / 视频 / 博主"); return; }
  const urls = urlsIn(text);
  if (!urls.length) {
    // 没有链接 = 想搜这个名字（歌、视频、博主都算）。别让人再换框，直接切到「搜索」开搜
    input.value = "";
    input.style.height = "auto";
    renderDetected([]);
    applyTab("music");
    const mq = $("#mQuery");
    if (mq) mq.value = text;
    musicSearch(text);
    return;
  }
  input.value = "";
  input.style.height = "auto";
  renderDetected([]);
  flashComposer();
  await submitBlocks([{ text }], urls);
}

/* ---------- 粘贴感知 ---------- */
const input = $("#input");
const composer = $("#composer");

input.addEventListener("paste", (e) => {
  const cd = e.clipboardData || window.clipboardData;
  const text = cd ? cd.getData("text") : "";
  if (!text) return;
  const urls = urlsIn(text);
  if (!urls.length) return;           // 不是链接：正常插入文字
  if (!autoPaste) {                   // 手动模式：先落进输入框，等用户点按钮
    setTimeout(() => { renderDetected(urlsIn(input.value)); autoGrow(); }, 30);
    return;
  }
  e.preventDefault();                 // 自动模式：不落输入框，直接成批下载
  flashComposer();
  submitBlocks([{ text }], urls);
});

input.addEventListener("input", () => {
  autoGrow();
  renderDetected(urlsIn(input.value));
});

function autoGrow() {
  input.style.height = "auto";
  input.style.height = Math.min(input.scrollHeight, 260) + "px";
}

input.addEventListener("keydown", (e) => {
  if (e.key !== "Enter" || e.isComposing) return;   // 输入法选词时的回车不算
  if (e.shiftKey) return;                            // Shift+Enter 换行
  e.preventDefault();
  submitBox();
});

/* 拖文字进来也认 */
["dragenter", "dragover"].forEach((t) => {
  composer.addEventListener(t, (e) => { e.preventDefault(); composer.classList.add("drag"); });
});
["dragleave", "drop"].forEach((t) => {
  composer.addEventListener(t, (e) => { e.preventDefault(); composer.classList.remove("drag"); });
});
composer.addEventListener("drop", (e) => {
  const text = e.dataTransfer ? e.dataTransfer.getData("text") : "";
  if (!text) return;
  const urls = urlsIn(text);
  if (!urls.length) return;
  if (autoPaste) { flashComposer(); submitBlocks([{ text }], urls); }
  else { input.value = (input.value ? input.value + "\n" : "") + text; autoGrow(); renderDetected(urlsIn(input.value)); }
});

$("#submit").onclick = submitBox;

/* 焦点在别处（比如刚点过卡片）时直接 Ctrl+V 也认 */
document.addEventListener("paste", (e) => {
  const el = e.target;
  const tag = (el && el.tagName ? el.tagName : "").toLowerCase();
  // 输入框里粘贴就正常粘贴（设置里的目录、接口地址都要能填）
  if (tag === "input" || tag === "textarea" || (el && el.isContentEditable)) return;
  const cd = e.clipboardData || window.clipboardData;
  const text = cd ? cd.getData("text") : "";
  if (!text) return;
  const urls = urlsIn(text);
  if (!urls.length) return;
  if (autoPaste) {
    e.preventDefault();
    flashComposer();
    submitBlocks([{ text }], urls);
  } else {
    input.value = (input.value ? input.value + "\n" : "") + text;
    autoGrow();
    renderDetected(urlsIn(input.value));
    input.focus();
  }
});

/* 不管在「链接下载」还是「搜索」框里拿到的是链接，都走这里：
   主页 / 合集（含短链）→ 切到「合集 / 主页」列作品；其它链接 → 走下载。
   autoPaste 关掉时链接留在「链接下载」框里，等用户点「开始下载」。 */
async function routeLinkText(text, urls) {
  applyTab("video", true);
  if (autoPaste) {
    flashComposer();
    await submitBlocks([{ text }], urls);
  } else {
    restoreLinkDraft([{ text }]);
    input.focus();
    toast("链接已放进下载框，点「开始下载」");
  }
}

/* 在搜索框里粘了一条链接：别当歌名搜，直接按链接路由（主页进合集页，其它去下载） */
const mQuery = $("#mQuery");
if (mQuery) {
  mQuery.addEventListener("paste", (e) => {
    const cd = e.clipboardData || window.clipboardData;
    const text = cd ? cd.getData("text") : "";
    const urls = urlsIn(text);
    if (!urls.length) return;
    e.preventDefault();
    routeLinkText(text, urls);
  });
}

$("#autoPaste").addEventListener("change", (e) => {
  autoPaste = e.target.checked;
  localStorage.setItem("autoPaste", autoPaste ? "1" : "0");
  renderDetected(urlsIn(input.value));
  toast(autoPaste ? "粘贴后自动开始下载" : "粘贴后点「开始下载」");
});

/* ---------- 账号登录 ---------- */
let loginSig = "";
let defaultBrowser = null;
let extInfo = null;
let lastLogged = null;

/* 首页「还差一步」横幅 / 设置按钮红点 / 引导弹窗的状态。
   扩展刚装会被浏览器注入页面并自报家门，所以打开页面先等 2.5 秒再决定要不要
   催装 —— 不然装过的人每次开软件都会看到横幅闪一下。 */
const EXT_HIDE_KEY = "vdlExtHide";
const EXT_CACHE_KEY = "vdlExtCache";
let extCache = null;
try { extCache = JSON.parse(localStorage.getItem(EXT_CACHE_KEY) || "null"); } catch (e) {}
let extBannerReady = !!(extCache && !extCache.synced && !extCache.known && !extCache.stale);
let extBannerTimer = 0;
let guideNoted = false;

function extBannerCanShow() {
  const inf = extInfo || extCache;
  if (!inf || inf.synced || inf.known || inf.stale) return false;
  try { if (sessionStorage.getItem(EXT_HIDE_KEY) === "1") return false; } catch (e) {}
  return true;
}

function applyExtBanner() {
  const show = extBannerCanShow() && extBannerReady;
  const bar = $("#extBanner"), dot = $("#setDot");
  if (bar) bar.hidden = !show;
  if (dot) dot.hidden = !show;
}

function renderExtBanner() {
  if (!extBannerCanShow()) {
    if (extBannerTimer) { clearTimeout(extBannerTimer); extBannerTimer = 0; }
    applyExtBanner();
    return;
  }
  if (!extBannerReady && !extBannerTimer) {
    extBannerTimer = setTimeout(() => {
      extBannerTimer = 0;
      extBannerReady = true;
      applyExtBanner();
      loadLogins(true);           // 再问一次，别让扩展刚上报就白等
    }, extCache ? 0 : 800);
  }
  applyExtBanner();
}

/* 引导弹窗开着的时候，扩展一同步上就翻成「已连接」，过一会儿自己关掉 */
function syncExtGuide() {
  const g = $("#extGuide");
  if (!g || !g.classList.contains("on")) { guideNoted = false; return; }
  const synced = !!(extInfo && extInfo.synced);
  const ok = $("#egOk"), wait = $("#egWait");
  if (ok) ok.hidden = !synced;
  if (wait) wait.hidden = synced;
  if (synced && !guideNoted) {
    guideNoted = true;
    toast("小助手已连上，不用再点了");
    setTimeout(() => {
      const g2 = $("#extGuide");
      if (g2 && g2.classList.contains("on") && extInfo && extInfo.synced) closeAllDrawers();
    }, 1500);
  }
}

function openExtGuide() {
  const g = $("#extGuide");
  if (!g) return;
  guideNoted = false;
  const synced = !!(extInfo && extInfo.synced);
  const ok = $("#egOk"), wait = $("#egWait");
  if (ok) ok.hidden = !synced;
  if (wait) wait.hidden = synced;
  showDrawer("#extGuide", "#closeGuide");
  loadLogins(true);
}

async function extStep(step, btn) {
  if (btn) btn.disabled = true;
  let r = null;
  try { r = await post("/api/login/setup_ext", { step }); } catch (e) {}
  if (btn) btn.disabled = false;
  if (!r || !r.ok) { toast((r && r.error) || "没成功，再点一次"); return; }
  toast(r.msg || "好了", step === "show" ? 3200 : 7000);
}

async function loadLogins(force) {
  try {
    const r = await fetch("/api/login/state");
    const d = await r.json();
    defaultBrowser = d.default_browser || null;
    extInfo = d.extension || null;
    if (extInfo) {
      try {
        extCache = { synced: !!extInfo.synced, known: !!extInfo.known, stale: !!extInfo.stale };
        localStorage.setItem(EXT_CACHE_KEY, JSON.stringify(extCache));
      } catch (e) {}
    }
    renderExtBanner();
    syncExtGuide();
    const list = d.sites || [];
    // 扩展把登录态送进来时，界面自己变「已登录」；再给一句人话确认，
    // 用户不用一直盯着面板等。
    if (lastLogged) {
      const added = list.filter((s) => s.logged_in && !lastLogged.includes(s.id));
      if (added.length) toast(`${added.map((s) => s.name).join("、")} 已登录，可以下了`);
    }
    lastLogged = list.filter((s) => s.logged_in).map((s) => s.id);
    const sig = JSON.stringify([list, d.status, defaultBrowser, extInfo]);
    if (sig === loginSig && !force) return;
    loginSig = sig;
    renderLogins(list, d.status || {});
  } catch (e) {}
}

function renderLogins(sites, status) {
  const box = $("#logins");
  if (!box || !sites || !sites.length) return;   // 还没拉到，先别把空列表画上去
  const busy = status.state === "opening" || status.state === "waiting";
  box.innerHTML = "";

  // 一个列表：按常用度排，抖音 / B站 / 小红书排最前；确实必须登录的只加一个小标签「需登录」
  const ordered = sites.slice().sort((a, b) => loginRank(a.id) - loginRank(b.id));
  const list = document.createElement("div");
  list.className = "lg-list";
  ordered.forEach((s) => list.appendChild(loginRow(s, status, busy)));
  box.appendChild(list);

  const mustSites = sites.filter((s) => s.required);
  const must = mustSites.length;
  const on = sites.filter((s) => s.logged_in).length;
  const onReq = mustSites.filter((s) => s.logged_in).length;
  const sum = $("#acctSummary");
  if (sum) {
    sum.textContent = on
      ? `已登录 ${on} 个平台` + (must && onReq < must ? ` · 必须登录的还差 ${must - onReq} 个` : "")
      : `只有 ${must} 个平台必须登录，其余可跳过`;
  }
  const num = $("#acctNum");
  if (num) num.textContent = String(on);
  const mustEl = $("#acctMust");
  if (mustEl) mustEl.textContent = must ? `必须登录的 ${must} 个 · 已登 ${onReq}` : "";
  const prog = $("#acctProg");
  if (prog) {
    // 进度只看「必须登录的」：可选平台登不登都不影响能不能用，拿 18 当分母只会让人永远觉得差得远
    const pct = must ? Math.round(onReq * 100 / must) : (on ? 100 : 0);
    prog.style.width = pct + "%";
    prog.classList.toggle("full", must > 0 && onReq >= must);
  }
  renderExt();
  renderLoginBar(status, busy);
}

/* 「怎么装」展开 / 收起：高度平滑过渡，别让整个面板因内容突然撑高而跳一下 */
function setExtHowOpen(open, animate) {
  const tg = $("#egToggle"), body = $("#egBody");
  if (!tg || !body) return;
  const isOpen = !body.hidden;
  tg.setAttribute("aria-expanded", open ? "true" : "false");
  if (open === isOpen && !body._egAnim) return;
  const finish = (a, after) => {
    if (body._egAnim === a) {
      body._egAnim = null;
      body.classList.remove("eg-anim");
      if (after) after();
    }
  };
  if (body._egAnim) {
    const old = body._egAnim;
    body._egAnim = null;
    try { old.cancel(); } catch (e) {}
    body.classList.remove("eg-anim");
  }
  const reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (!animate || reduce || !body.animate) {
    body.hidden = !open;
    return;
  }
  body.classList.add("eg-anim");
  if (open) {
    body.hidden = false;
    const h = body.offsetHeight;
    const a = body.animate([
      { height: "0px", marginTop: "0px", opacity: 0 },
      { height: h + "px", marginTop: "10px", opacity: 1 },
    ], { duration: 260, easing: "cubic-bezier(.16,1,.3,1)" });
    body._egAnim = a;
    a.onfinish = () => finish(a);
    a.oncancel = () => finish(a);
  } else {
    const h = body.offsetHeight;
    const a = body.animate([
      { height: h + "px", marginTop: "10px", opacity: 1 },
      { height: "0px", marginTop: "0px", opacity: 0 },
    ], { duration: 180, easing: "cubic-bezier(.4,0,.2,1)" });
    body._egAnim = a;
    a.onfinish = () => finish(a, () => { body.hidden = true; });
    a.oncancel = () => finish(a);
  }
}

/* 一键装小助手：真正读登录态的是扩展，这边只负责把安装压成一个按钮 */
async function setupExt() {
  const btn = $("#btnExtSetup");
  if (btn) btn.disabled = true;
  const r = await post("/api/login/setup_ext", {});
  if (btn) btn.disabled = false;
  if (!r.ok) { toast(r.error || "没打开，稍后再试一次"); return; }
  setExtHowOpen(true, true);
  toast(r.msg || "文件夹已选中", 5200);
  setTimeout(() => loadLogins(true), 3000);
}

/* 后端已经把「浏览器里那版」和「磁盘上这版」都报上来了，
   以前没用上，导致浏览器卡在 1.1.0 时界面还一片「已连上」，用户根本不知道该刷新。 */
function extVerCmp(a, b) {
  const pa = String(a || "").split(".").map(x => parseInt(x, 10) || 0);
  const pb = String(b || "").split(".").map(x => parseInt(x, 10) || 0);
  for (let i = 0; i < Math.max(pa.length, pb.length); i++) {
    const x = pa[i] || 0, y = pb[i] || 0;
    if (x > y) return 1;
    if (x < y) return -1;
  }
  return 0;
}

function renderExt() {
  const card = $("#extCard");
  if (!card) return;
  const synced = !!(extInfo && extInfo.synced);
  const ev = (extInfo && extInfo.version) || "";
  const dv = (extInfo && extInfo.disk_version) || "";
  // 版本落后是最硬的证据；站点清单缺失是老办法的兜底
  const behind = !!(ev && dv && extVerCmp(dv, ev) > 0);
  const stale = !!(extInfo && extInfo.stale) || behind;
  const badge = $("#extBadge");
  if (badge) {
    badge.textContent = behind ? "浏览器里还是旧版"
      : stale ? "扩展要更新" : (synced ? "已连上" : "第一次要装");
    badge.className = stale ? "ext-badge warn" : (synced ? "ext-badge on" : "ext-badge");
  }
  const btn = $("#btnExtSetup");
  if (btn) {
    btn.textContent = behind ? "刷新扩展（只需这一次）"
      : stale ? "更新扩展" : (synced ? "重新检查" : "一键安装（30 秒）");
    btn.onclick = stale
      ? refreshExt
      : (synced ? () => { loadLogins(true); toast("已重新检查"); } : setupExt);
  }
  const how = $("#extHow");
  if (how) how.hidden = synced && !stale;   // 装好就别再占着位置
  card.classList.toggle("missing", !!(extInfo && !extInfo.exists));
  renderSyncNote();
}

/* 上次同步结果：哪个平台为什么没成（缺 cookie / 浏览器里没登录 / 被拒），
   直接摆在账号面板里，不用再去翻扩展自己的状态。 */
function renderSyncNote() {
  const box = $("#syncNote");
  if (!box) return;
  const ls = extInfo && extInfo.last_sync;
  if (!ls || !ls.at) { box.hidden = true; box.classList.remove("open"); return; }
  const failed = ls.failed || [];
  const missing = ls.missing || [];
  const t = new Date(ls.at * 1000).toLocaleTimeString("zh-CN",
    { hour: "2-digit", minute: "2-digit", hour12: false });
  // 后端消息里已经带了平台名和「先去网站登一次」的尾巴，面板里精简一下
  const why = (x) => String(x.msg || "")
    .replace(x.name + " ", "").replace("，先去网站登一次", "");
  const bits = ["上次同步 " + t, "成功 " + (ls.ok || 0) + " 个"];
  if (failed.length) bits.push(failed.length + " 个没同步上");
  else if (missing.length) bits.push(missing.length + " 个未登录");
  const detail = [
    ...failed.map((x) => x.name + "：" + why(x)),
    ...missing.map((x) => x.name + "：浏览器里还没登录它"),
  ];
  const open = box.classList.contains("open");
  box.innerHTML = "";
  const line = document.createElement("span");
  line.innerHTML = esc(bits.join(" · ")) + (detail.length
    ? '<span class="more">' + (open ? "收起" : "详情 ›") + "</span>" : "");
  box.appendChild(line);
  if (detail.length) {
    const det = document.createElement("div");
    det.className = "detail";
    det.innerHTML = detail.map(esc).join("<br>");
    box.appendChild(det);
  }
  box.title = detail.join("\n");
  box.classList.toggle("bad", failed.length > 0);
  box.hidden = false;
  box.onclick = () => {
    if (!detail.length) return;
    const nowOpen = !box.classList.contains("open");
    box.classList.toggle("open", nowOpen);
    const more = box.querySelector(".more");
    if (more) more.textContent = nowOpen ? "收起" : "详情 ›";
    refreshDrawerFades();
  };
}

/* 扩展更新：Chrome 不会热更新「加载未打包」的扩展代码，必须手点一次刷新。
   点按钮时就顺手把地址写进剪贴板，提示只讲要做的那一步；
   复制失败时把按钮换成「复制地址」兜底，长串地址始终不塞进提示正文。 */
function copyExtAddress() {
  if (!navigator.clipboard || !navigator.clipboard.writeText) return Promise.reject(new Error("clipboard unavailable"));
  return navigator.clipboard.writeText("chrome://extensions");
}
async function retryCopyExt() {
  try {
    await copyExtAddress();
    toast("已复制，粘到浏览器地址栏回车打开", 5500);
  } catch (e) {
    toast("复制没成功，再点一次按钮试试", 6500);
  }
}
function refreshExt() {
  // 复制必须趁点击手势还在时发起，不能先渲染提示再等
  const pending = copyExtAddress();
  toast("只需这一次：去扩展页点刷新箭头，之后软件更新会自己带扩展升级", 14000, {
    label: "再复制",
    fn: retryCopyExt,
  });
  pending.catch(() => {
    const tip = $("#toast");
    if (!tip.classList.contains("on") || tip.textContent.indexOf("只需这一次") !== 0) return;
    toast("去扩展页点「下载器同步」的刷新箭头，再回来点重新检查", 14000, {
      label: "复制地址",
      fn: retryCopyExt,
    });
  });
}

/* 登录列表的常用度顺序：最高频的排前面，新用户第一眼就能看到自己认识的平台 */
const LOGIN_ORDER = ["douyin", "bilibili", "xiaohongshu", "kuaishou", "weibo",
  "music_netease", "yuanbao", "music_qqmusic", "baidu", "quark", "uc", "xunlei",
  "pan115", "123pan", "c139", "guangya", "suno", "instagram"];
function loginRank(id) {
  const i = LOGIN_ORDER.indexOf(id);
  return i < 0 ? LOGIN_ORDER.length : i;
}

function loginRow(s, status, busy) {
  const row = document.createElement("div");
  row.className = "login-row";
  row.dataset.id = s.id;                 // 「去登录」提示靠它定位到这一行
  const running = busy && status.platform === s.id;
  const acc = s.account || {};
  // cookie 文件在，但账号接口说失效了 → 老实显示「已失效」，别骗人
  const dead = !!(acc.error && String(acc.error).indexOf("失效") >= 0);
  const on = !dead && (!!s.logged_in || !!acc.ok);
  const stCls = running ? "st run" : (dead ? "st bad" : (on ? "st ok" : "st"));
  const stText = running ? "等待中" : (dead ? "已失效" : (on ? "已登录" : "未登录"));
  // 账号名和会员徽标跟在平台名后面：一行读完，不再多占一行把列表撑高
  const who = on && acc.ok && acc.name
    ? `<i class="acc" title="账号：${esc(acc.name)}">${esc(acc.name)}</i>` : "";
  const vip = on && acc.ok && acc.vip
    ? `<em class="vip" title="${esc(acc.detail || "VIP")}">${esc(acc.detail || "VIP")}</em>` : "";
  // 已登录的站点也保留「登录」按钮：换号、刷新登录态都靠它。
  // 不再单独放「退出」——占位置，且用户在网站里退出后会重新同步覆盖，没必要在这多一个按钮。
  // 没登录时不再写一遍「未登录」（18 行全一样，纯噪音）：只留「登录」按钮；
  // 登录了才显示绿点 + 已登录，进行中 / 失效这种例外状态照常写出来
  const needTag = s.required && !on && !running && !dead
    ? '<em class="need" title="这个平台必须登录才能下">需登录</em>' : "";
  const stHTML = (on || running || dead) ? `<span class="${stCls}">${stText}</span>` : "";
  row.innerHTML = iconHTML(s.id)
    + `<span class="nm"><span class="nm-p">${esc(acctName(s))}</span>${needTag}${who}${vip}</span>`
    + stHTML
    + `<span class="acts">`
    + `<button type="button" data-act="login" title="打开${esc(acctName(s))}登录页，登录完这边会自动显示">登录</button>`
    + `</span>`;
  row.title = (acc.error && String(acc.error)) ? String(acc.error)
    : (s.sync_msg ? String(s.sync_msg) : (s.tip || ""));

  const lb = row.querySelector('[data-act="login"]');
  lb.disabled = busy;
  lb.onclick = () => startLogin(s.id);
  return row;
}

function renderLoginBar(status, busy) {
  const bar = $("#loginBar");
  if (!bar) return;
  bar.innerHTML = "";
  bar.classList.remove("on");
  const show = (text, withCancel) => {
    bar.classList.add("on");
    const sp = document.createElement("span");
    sp.textContent = text;
    bar.appendChild(sp);
    if (withCancel) {
      const b = document.createElement("button");
      b.textContent = "取消";
      b.onclick = async () => { await post("/api/login/cancel", {}); loadLogins(true); };
      bar.appendChild(b);
    }
  };
  if (busy) {
    show(status.msg || "请在浏览器里完成登录", true);
  } else if (status.state === "opened") {
    const synced = !!(extInfo && extInfo.synced);
    show(synced ? "网页已打开 · 登录完就好" : "网页已打开", false);
    if (!synced) {
      const b = document.createElement("button");
      b.className = "go";
      b.textContent = "一键装小助手";
      b.onclick = () => setupExt();
      bar.appendChild(b);
    }
  } else if (["done", "error", "timeout", "closed"].includes(status.state)) {
    show(status.msg || "", false);
  }
}

async function startLogin(pid) {
  const r = await post("/api/login/start", { platform: pid });
  // 别把后端那句「已在 Chrome 里打开 X」原样念出来，说清楚下一步：
  // 去网站登录，回来这边会自动认到。
  toast(r.ok ? "已打开登录页，登录完这边会自动显示" : (r.error || "打不开浏览器"));
  loadLogins(true);
}

/* 脚本在 body 末尾加载，DOM 已经就绪，直接绑 */
if (typeof document !== "undefined") {
  const _es = $("#btnExtSetup");
  if (_es) _es.onclick = setupExt;

  // 「怎么装」默认收着，点一下展开，高度平滑过渡不跳动
  const _tg = $("#egToggle");
  if (_tg) {
    _tg.addEventListener("click", () => {
      const _body = $("#egBody");
      if (_body) setExtHowOpen(_body.hidden, true);
    });
  }

  // 教程图在抽屉里太小，点一下铺满屏幕看
  const _box = $("#shotBox"), _img = $("#shotImg");
  if (_box && _img) {
    document.querySelectorAll(".gpic").forEach((el) => {
      el.addEventListener("click", () => {
        // 小图是局部特写，点开换成整页，能看出它在页面哪个角落
        _img.src = el.getAttribute("data-full") || el.getAttribute("src") || "";
        _box.hidden = false;
      });
    });
    const closeShot = () => { _box.hidden = true; _img.removeAttribute("src"); };
    _box.addEventListener("click", closeShot);
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && !_box.hidden) closeShot();
    });
  }

  // 图取不回来时别留一个破图标 + 一行灰字，直接说清楚怎么办
  document.querySelectorAll("#extHow img.gpic").forEach((el) => {
    el.addEventListener("error", () => {
      const holder = el.parentNode;
      if (!holder) return;
      const tip = document.createElement("div");
      tip.className = "gt";
      tip.innerHTML = '<span class="gn">!</span>'
        + "<span>图没加载出来，把软件完全退出再打开一次就好。</span>";
      el.remove();
      holder.appendChild(tip);
    });
  });
}

/* ---------- 下载目录 ---------- */
async function openPicker(btn, label) {
  if (btn) {
    btn.disabled = true;
    btn.textContent = "对话框已打开…";
  }
  let picked = "";
  try {
    const r = await post("/api/pickdir", { path: cfg.out_dir });
    if (r && r.ok && r.path) picked = r.path;
    else if (r && !r.canceled) toast(r.error || "对话框没打开，可以直接填路径");
  } catch (e) {
    toast("对话框没打开，可以直接填路径");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = label;
    }
  }
  return picked;
}

async function saveDir(path) {
  const r = await post("/api/config", { out_dir: path });
  if (r && r.ok) { cfg = r.config; return true; }
  if (r && r.error) toast(r.error, 3600);
  return false;
}

/* 默认目录直接开下，不再拦一个「存哪儿」的弹窗打断粘贴。
   只在第一次悄悄说一句文件去哪了，想换随时去设置里点「浏览」。 */
async function ensureDir() {
  if (!cfg || !cfg.out_dir) {
    try { await poll(); } catch (e) {}   // 配置还没拉下来，先等一次
  }
  if (!ensureDir._told && cfg && !cfg.out_dir_set) {
    ensureDir._told = true;
    toast(`文件会存到 ${cfg.out_dir || "默认文件夹"} · 想改去设置`, 4200);
  }
  return true;
}

/* 下载位置弹窗：改目录 + 勾「默认此位置」（不勾就每次下载前先选位置） */
function openDirPop() {
  if (!cfg) return;
  const p = $("#dirPopPath");
  if (p) p.value = cfg.out_dir || "";
  const def = $("#dirDefault");
  if (def) def.checked = !cfg.out_dir_ask;
  showDrawer("#dirPop", "#closeDirPop");
}
async function openOutDir() {
  const r = await post("/api/open", {});
  if (!r || !r.ok) toast((r && r.error) || "打不开");
}
const _dirOpenBtn = $("#dirPopOpen");
if (_dirOpenBtn) _dirOpenBtn.onclick = async () => {
  await openOutDir();
  closeAllDrawers();
};
const _dirPickBtn = $("#dirPopPick");
if (_dirPickBtn) _dirPickBtn.onclick = async () => {
  const picked = await openPicker(_dirPickBtn, "更改");
  if (!picked) return;
  if (await saveDir(picked)) {
    const p = $("#dirPopPath");
    if (p) p.value = picked;
    renderIdleTip();
    toast("下载位置已改成 " + picked, 3600);
  }
};
const _dirDef = $("#dirDefault");
if (_dirDef) _dirDef.onchange = async () => {
  const want = _dirDef.checked;
  const r = await post("/api/config", { out_dir_ask: !want });
  if (r && r.ok) {
    cfg = r.config;
    toast(want ? "已设为默认下载位置" : "以后每次下载前会先让你选位置", 3400);
  } else {
    _dirDef.checked = !want;
    toast((r && r.error) || "没保存上", 3400);
  }
};

/* ---------- 设置 ---------- */
/* 常用页 / 高级页同一张卡片里换，卡片高度是死的，所以不会跳 */
function setPane(adv) {
  const main = $("#setMain"), ex = $("#setAdv");
  if (!main || !ex) return;
  adv = !!adv;
  main.hidden = adv;
  ex.hidden = !adv;
  if ($("#setBack")) $("#setBack").hidden = !adv;
  if ($("#setTitle")) $("#setTitle").textContent = adv ? "高级" : "设置";
  if ($("#openAdv")) $("#openAdv").hidden = adv;
  const body = $("#drawer .drawer-body");
  if (body) body.scrollTop = 0;   // 每页都从头看
  refreshDrawerFades();
}

let drawerTrigger = null;

function showDrawer(selector, initialFocus) {
  if (!$(".modal.on")) drawerTrigger = document.activeElement;
  const t0 = performance.now();
  closeAllDrawers(true);
  const drawer = $(selector);
  drawer.inert = false;
  $(".wrap").inert = true;
  $("#mask").classList.add("on");
  drawer.classList.add("on");
  $(initialFocus).focus({ preventScroll: true });
  // 内容多是异步填进来的（登录态、支持网站列表），尺寸要等这一帧才知道
  refreshDrawerFades();
  requestAnimationFrame(refreshDrawerFades);
  // 抬眼看看这一下到底卡没卡：首帧要四百毫秒往上，说明这台跟不上（显卡被
  // 降级、机器正忙），之后弹窗就改成一帧淡入，不再陪它等动画。
  requestAnimationFrame(() => requestAnimationFrame(() => {
    if (performance.now() - t0 > 400 &&
        !document.documentElement.classList.contains("slow-render")) {
      document.documentElement.classList.add("slow-render");
    }
  }));
}

function openDrawer() {
  showDrawer("#drawer", "#closeSet");
  setPane(false);
  $("#cfgOut").value = cfg.out_dir || "";
  $("#cfgQuality").value = cfg.quality || "best";
  if ($("#cfgCookies")) $("#cfgCookies").value = cfg.cookies_file || "";
  $("#cfgConc").value = String(cfg.concurrency || 3);
  if ($("#cfgNameTpl")) $("#cfgNameTpl").value = cfg.name_tpl || "";
  syncNameUI();
  $("#cfgCover").checked = !!cfg.save_cover;
  $("#cfgSubs").checked = !!cfg.down_subs;
  $("#cfgDanmaku").checked = !!cfg.save_danmaku;   // 默认关
  $("#cfgDesc").checked = !!cfg.save_desc;         // 默认关
  if ($("#cfgAuthorDir")) $("#cfgAuthorDir").checked = cfg.author_dir !== false;   // 默认开
  if ($("#cfgBackground")) $("#cfgBackground").checked = cfg.background !== false; // 默认开
  if ($("#cfgAutoUpdate")) $("#cfgAutoUpdate").checked = cfg.auto_update !== false; // 默认开
  syncQuitHint();
  loadLogins(true);          // 只为刷新「已登录 n/8」这行摘要
}

/* 「常驻后台」开关旁边的说明跟着状态变：开了就别再写「关窗口就是退出」 */
function syncQuitHint() {
  const box = $("#cfgBackground"), hint = $("#quitHint");
  if (!box || !hint) return;
  hint.textContent = box.checked
    ? "关窗口后缩到右下角托盘继续下载，点托盘图标回到这里；要退出用「彻底退出」。"
    : "关窗口就是退出；后台没退干净、进程还在时才点这里。";
}

/* pid 是可选的：从「去登录」提示跳过来时，直接滚到那家平台并闪一下，
   省得用户自己在一列长得一样的条目里找。 */
async function openAcct(pid) {
  showDrawer("#acctDrawer", "#closeAcct");
  try { await loadLogins(true); } catch (e) {}
  if (pid) focusPlatform(pid);
}

function focusPlatform(pid) {
  const box = $("#logins");
  const row = box && box.querySelector('[data-id="' + pid + '"]');
  if (!row) return;
  row.scrollIntoView({ block: "center", behavior: "smooth" });
  row.classList.remove("hit");
  void row.offsetWidth;                  // 强制回流，连点同一个也能重放动画
  row.classList.add("hit");
  const b = row.querySelector('[data-act="login"]');
  if (b && !b.disabled) b.focus({ preventScroll: true });
  setTimeout(() => row.classList.remove("hit"), 2600);
}

/* 任务里的平台名（qqmusic / netease / bilibili…）对上登录页的站点 id */
function siteIdOf(plat) {
  if (!plat) return "";
  if (plat === "netease") return "music_netease";
  if (plat === "qqmusic") return "music_qqmusic";
  if (plat === "kugou") return "";       // 酷狗没有登录项
  return plat;
}

/* instant=true 用在「弹窗换弹窗」时：旧的直接消失，别和新弹窗在同一位置叠一下 */
function closeAllDrawers(instant) {
  instant = instant === true;
  ["#drawer", "#acctDrawer", "#histDrawer", "#cmsDrawer", "#tipDrawer", "#extGuide", "#dirPop"].forEach((s) => {
    const el = $(s);
    if (!el) return;
    el.inert = true;
    if (instant && el.classList.contains("on")) {
      el.classList.add("instant");
      el.classList.remove("on");
      // 等两帧让无动画状态生效，再恢复过渡，下次开合照样有动画
      requestAnimationFrame(() => requestAnimationFrame(() => el.classList.remove("instant")));
    } else {
      el.classList.remove("on");
    }
  });
  $("#mask").classList.remove("on");
  if (!instant) {
    $(".wrap").inert = false;
    if (drawerTrigger?.isConnected) drawerTrigger.focus({ preventScroll: true });
    drawerTrigger = null;
  }
}

$("#openSet").onclick = openDrawer;
$("#closeSet").onclick = closeAllDrawers;
if ($("#openTip")) $("#openTip").onclick = () => showDrawer("#tipDrawer", "#closeTip");
if ($("#closeTip")) $("#closeTip").onclick = closeAllDrawers;
if ($("#closeDirPop")) $("#closeDirPop").onclick = closeAllDrawers;
$("#openAcct").onclick = () => openAcct();
$("#closeAcct").onclick = closeAllDrawers;
$("#mask").onclick = closeAllDrawers;

// 弹窗满屏铺着，点卡片外面的空白等于点遮罩，一样关掉
["#drawer", "#acctDrawer", "#histDrawer", "#cmsDrawer", "#tipDrawer", "#extGuide", "#dirPop"].forEach((s) => {
  const el = $(s);
  if (!el) return;
  el.addEventListener("mousedown", (e) => {
    if (e.target === el) closeAllDrawers();
  });
});

// 首页横幅 / 安装引导弹窗
if ($("#ebGo")) $("#ebGo").onclick = () => openExtGuide();
if ($("#ebX")) $("#ebX").onclick = () => {
  try { sessionStorage.setItem(EXT_HIDE_KEY, "1"); } catch (e) {}
  applyExtBanner();
};
if ($("#closeGuide")) $("#closeGuide").onclick = closeAllDrawers;
if ($("#egDone")) $("#egDone").onclick = closeAllDrawers;
if ($("#egUrl")) $("#egUrl").onclick = () => extStep("url", $("#egUrl"));
if ($("#egDir")) $("#egDir").onclick = () => extStep("dir", $("#egDir"));
if ($("#egShow")) $("#egShow").onclick = () => extStep("show", $("#egShow"));

/* 面板滚动条平时隐形，滚的时候才浮出来一会儿；上下还有内容时，边缘那一行
   用淡出收尾 —— 不然窗口一缩，底部就是半行字被硬切在按钮条上的那种断头。
   都用 class 标记，不额外套一层渐变压条，免得卡片高度跟着变。 */
const drawerBodies = Array.from(document.querySelectorAll(".drawer-body"));

function syncDrawerFade(body) {
  const over = body.scrollHeight - body.clientHeight > 1;
  const top = body.scrollTop;
  const left = body.scrollHeight - body.clientHeight - top;
  body.classList.toggle("fade-top", over && top > 2);
  body.classList.toggle("fade-bot", over && left > 2);
}

function refreshDrawerFades() {
  drawerBodies.forEach(syncDrawerFade);
}

drawerBodies.forEach((body) => {
  let timer = 0;
  body.addEventListener("scroll", () => {
    body.classList.add("is-scrolling");
    syncDrawerFade(body);
    clearTimeout(timer);
    timer = setTimeout(() => body.classList.remove("is-scrolling"), 760);
  }, { passive: true });
  // 卡片高度会随窗口变，高度一变「还有没有内容在下面」就变了
  if (window.ResizeObserver) new ResizeObserver(() => syncDrawerFade(body)).observe(body);
});

// 少用的东西收进「高级选项」那一页：点进去、点左上角箭号回来
if ($("#openAdv")) $("#openAdv").onclick = () => setPane(true);
if ($("#setBack")) $("#setBack").onclick = () => setPane(false);

/* ---------- 文件命名：下拉预设 + 可点标签 ---------- */
const NAME_PRESETS = {
  "": "",
  "{date}_{platform}_{author}_{title}": "{date}_{platform}_{author}_{title}",
  "{platform}_{author}_{title}": "{platform}_{author}_{title}",
  "{author}_{title}": "{author}_{title}",
  "{date}_{title}": "{date}_{title}",
};

const TOKEN_CN = {
  title: "标题", author: "作者", platform: "平台",
  date: "日期", time: "时间", id: "ID", kind: "类型",
};

function nameExample(tpl) {
  if (!tpl) return "";
  const fake = { title: "视频标题", author: "作者", platform: "抖音",
                 date: "20260101", time: "120000", id: "1234", kind: "视频" };
  let out = tpl;
  Object.keys(fake).forEach((k) => { out = out.split("{" + k + "}").join(fake[k]); });
  return out + ".mp4";
}

/* 「自定义」不摆在常用页的下拉里：模板和预设对不上时，这里补一个选项兜住，
   平时看不见它，也不会被「自定义…」这种字眼劝退。 */
function customNameOpt(pre) {
  let opt = pre.querySelector('option[value="__custom__"]');
  if (!opt) {
    opt = document.createElement("option");
    opt.value = "__custom__";
    opt.textContent = "自定义";
    pre.appendChild(opt);
  }
  return opt;
}

function dropCustomNameOpt(pre) {
  const opt = pre.querySelector('option[value="__custom__"]');
  if (opt) opt.remove();
}

/* 高级页改了模板 → 常用页的下拉跟着走；常用页选了预设 → 模板跟着走 */
function syncNameUI() {
  const pre = $("#cfgNamePre");
  const inp = $("#cfgNameTpl");
  const hint = $("#nameHint");
  if (!pre || !inp) return;
  const v = (inp.value || "").trim();
  if (!v || Object.prototype.hasOwnProperty.call(NAME_PRESETS, v)) {
    pre.value = v;
    dropCustomNameOpt(pre);
  } else {
    customNameOpt(pre).selected = true;
  }
  if (hint) {
    const ex = nameExample(v);
    hint.textContent = ex
      ? "示例：" + ex
      : "留空就用视频原标题。点上面的标签往里加，中间用下划线连起来。";
  }
}

if ($("#cfgNamePre")) {
  $("#cfgNamePre").addEventListener("change", () => {
    const pre = $("#cfgNamePre");
    const inp = $("#cfgNameTpl");
    if (pre.value !== "__custom__") {
      inp.value = pre.value;    // 选预设 = 直接换成那套模板
      dropCustomNameOpt(pre);
    }
    syncNameUI();
  });
  $("#cfgNameTpl").addEventListener("input", syncNameUI);
  $("#nameToks").addEventListener("click", (e) => {
    const b = e.target.closest(".tok");
    if (!b) return;
    const inp = $("#cfgNameTpl");
    const token = b.dataset.t || "";
    const pos = inp.selectionStart != null ? inp.selectionStart : inp.value.length;
    const before = inp.value.slice(0, pos);
    const after = inp.value.slice(inp.selectionEnd != null ? inp.selectionEnd : pos);
    // 光标在中间且两边都有内容时，自动补个下划线连起来
    let mid = token;
    if (before && !/[_.\-]$/.test(before)) mid = "_" + mid;
    inp.value = before + mid + after;
    const caret = (before + mid).length;
    inp.focus();
    try { inp.setSelectionRange(caret, caret); } catch (e) {}
    syncNameUI();
  });
}

/* ---------- 版本与更新 ---------- */
/* 全自动、全程不出声：后台发现新版就下，挑没人用的时候（人离开十来分钟 /
   关软件）自己换上去。界面上只在设置里留一行状态，正常情况用户根本看不到。
   只有「检查失败要手动下包」这种真需要人管的，才把 VPN 提示露出来。 */

function renderUpdateStatus(u) {
  if (!u) return;
  const msg = $("#updMsg"), bar = $("#updBar"), tip = $("#updTip"), btn = $("#checkUpd");
  const state = u.state || "idle";
  if (u.current && $("#curVer")) $("#curVer").textContent = "v" + u.current;
  // 有任务在排队 / 下载 / 暂停时先别让人点「现在就换」：换了这批就断了，等它自己下完换
  const busy = (lastTasks || []).some((t) => t.status === "queued" || t.status === "running" || t.status === "paused");
  if (state !== "idle" && msg) msg.dataset.pin = "";
  if (msg) {
    if (state === "idle") msg.textContent = u.detail || msg.dataset.pin || "";
    else if (state === "checking") msg.textContent = "正在检查…";
    else if (state === "downloading") msg.textContent = "正在下载新版 " + Math.round(u.percent || 0) + "%";
    else if (state === "waiting") {
      if (busy) msg.textContent = "新版已下好，下完这批会自动换上";
      else msg.innerHTML = "新版已下好，会在你不用的时候自动换上 · <a href=\"#\" id=\"updNow\">现在就换</a>";
    }
    else if (state === "applying") msg.textContent = "正在更新，马上回来…";
    else if (state === "done") msg.textContent = u.detail || "已更新好";
    else msg.innerHTML = (u.detail || "更新没成") +
      " · <a href=\"" + esc(u.manual_url || "") + "\" target=\"_blank\" rel=\"noreferrer\">下载安装包</a>";
  }
  if (bar) {
    const active = ["downloading", "waiting", "applying"].indexOf(state) >= 0;
    bar.hidden = !active;
    const fill = bar.querySelector("i");
    if (fill) fill.style.width = (state === "downloading" ? (u.percent || 0) : 100) + "%";
  }
  // 手动去 GitHub 下整包时一律提醒；自动下载只在没走代理时提醒，别常驻占位置
  const needTip = (state === "downloading" && u.proxy_hint) ||
    state === "error" || state === "manual";
  if (tip) tip.hidden = !needTip;
  if (btn) btn.textContent = ["downloading", "waiting", "applying"].indexOf(state) >= 0
    ? "正在更新" : "检查更新";
  const now = $("#updNow");
  if (now) now.onclick = async (e) => {
    e.preventDefault();
    await post("/api/update/apply", {});
  };
}

async function checkUpdate(manual) {
  const msg = $("#updMsg");
  const btn = $("#checkUpd");
  if (manual && msg) { msg.textContent = "正在检查…"; msg.dataset.pin = ""; }
  // 点下去要有反应：网络差的时候检查要等几秒，按钮不转圈用户就以为没点上
  if (manual && btn) {
    btn.disabled = true;
    btn.textContent = "检查中…";
  }
  try {
    const r = await fetch("/api/check_update").then((x) => x.json());
    if (r.current) {
      const cv = $("#curVer");
      if (cv) cv.textContent = "v" + r.current;
    }
    if (!r.ok) {
      if (msg) msg.textContent = manual ? (r.error || "检查失败，稍后再试") : "";
      if (manual) toast(r.error || "检查失败，稍后再试", 3200);
      return;
    }
    if (!r.has_update) {
      if (msg) { msg.textContent = "已是最新版"; msg.dataset.pin = "已是最新版"; }
      const bar = $("#updBar"), tip = $("#updTip");
      if (bar) bar.hidden = true;
      if (tip) tip.hidden = true;
      if (manual) toast("已是最新版 v" + r.current);
      return;
    }
    if (r.auto) {
      if (msg) msg.textContent = "发现新版 v" + r.latest + "，正在更新…";
      await post("/api/update/start", {});
      const s = await fetch("/api/update/status").then((x) => x.json());
      renderUpdateStatus(s.update);
    } else {
      if (msg) msg.innerHTML = "发现新版 v" + esc(r.latest) +
        " · <a href=\"" + esc(r.url) + "\" target=\"_blank\" rel=\"noreferrer\">下载安装包</a>";
      const tip = $("#updTip");
      if (tip) tip.hidden = false;
      toast("发现新版本 v" + r.latest, 3200);
    }
  } catch (e) {
    if (msg) msg.textContent = manual ? "检查失败，网络不通" : "";
  } finally {
    if (manual && btn) {
      btn.disabled = false;
      btn.textContent = "检查更新";
    }
  }
}
if ($("#checkUpd")) $("#checkUpd").onclick = () => checkUpdate(true);

$("#pickOut").onclick = async () => {
  const p = await openPicker($("#pickOut"), "更改");
  if (!p) return;
  $("#cfgOut").value = p;
  if (await saveDir(p)) toast("下载位置已改成 " + p, 3200);
};

$("#quitApp").onclick = async () => {
  const btn = $("#quitApp");
  btn.textContent = "正在退出…";
  btn.disabled = true;
  // 桌面壳里走壳的退出：能正确越过「常驻后台」把托盘和进程一起收掉
  if (window.appControls && typeof window.appControls.quit === "function") {
    try { window.appControls.quit(); } catch (e) {}
    return;
  }
  try { await post("/api/quit_now", {}); } catch (e) {}
  // 服务端会关掉，这里给个兜底提示
  setTimeout(() => {
    try { window.close(); } catch (e) {}
    setTimeout(() => {
      document.body.innerHTML =
        '<div style="display:flex;height:100vh;align-items:center;justify-content:center;' +
        'font:15px/1.7 system-ui;color:#6b7280;text-align:center">' +
        "已退出，窗口不会自己关的话，点右上角的 × 就行</div>";
    }, 300);
  }, 900);
};

/* ---------- 设置：改一下就存一下，不用记着点「完成」 ---------- */
function collectCfg() {
  const out = {
    out_dir: $("#cfgOut").value.trim(),
    quality: $("#cfgQuality").value,
    concurrency: parseInt($("#cfgConc").value, 10) || 3,
    name_tpl: ($("#cfgNamePre").value === "" ? "" : $("#cfgNameTpl").value.trim()),
    save_cover: $("#cfgCover").checked,
    down_subs: $("#cfgSubs").checked,
    save_danmaku: $("#cfgDanmaku").checked,
    save_desc: $("#cfgDesc").checked,
    author_dir: $("#cfgAuthorDir") ? $("#cfgAuthorDir").checked : true,
  };
  // 高级页里才有的项：没渲染就不发，别把已有配置读成空
  if ($("#cfgCookies")) out.cookies_file = $("#cfgCookies").value.trim();
  if ($("#cfgAutoUpdate")) out.auto_update = $("#cfgAutoUpdate").checked;
  return out;
}

async function pushCfg(patch) {
  try {
    const r = await post("/api/config", patch);
    if (r.ok) cfg = r.config;
    else if (r.error) toast(r.error, 3200);
  } catch (e) { /* 服务没起来时别刷错误，下次改动会再试 */ }
}

const cfgTimers = {};
function cfgLater(key, patch, wait = 420) {
  clearTimeout(cfgTimers[key]);
  cfgTimers[key] = setTimeout(() => pushCfg(patch), wait);
}
function nameTplNow() {
  return { name_tpl: $("#cfgNamePre").value === "" ? "" : $("#cfgNameTpl").value.trim() };
}

// 下拉 / 开关：改完立刻生效
[["#cfgQuality", () => ({ quality: $("#cfgQuality").value })],
 ["#cfgConc", () => ({ concurrency: parseInt($("#cfgConc").value, 10) || 3 })],
 ["#cfgCover", () => ({ save_cover: $("#cfgCover").checked })],
 ["#cfgSubs", () => ({ down_subs: $("#cfgSubs").checked })],
 ["#cfgDanmaku", () => ({ save_danmaku: $("#cfgDanmaku").checked })],
 ["#cfgDesc", () => ({ save_desc: $("#cfgDesc").checked })],
 ["#cfgAuthorDir", () => ({ author_dir: $("#cfgAuthorDir").checked })],
].forEach(([sel, get]) => {
  const el = $(sel);
  if (el) el.addEventListener("change", () => pushCfg(get()));
});

// 后台自动更新：改完立刻存；后端收到 true 会马上查一次
const autoUpdEl = $("#cfgAutoUpdate");
if (autoUpdEl) autoUpdEl.addEventListener("change", () => {
  pushCfg({ auto_update: autoUpdEl.checked });
  if ($("#updMsg")) $("#updMsg").dataset.pin = "";
  toast(autoUpdEl.checked ? "已开启后台自动更新：空闲时自动换新版"
    : "已关闭后台自动更新：想更新时点「检查更新」", 3200);
});

// 命名模板：恢复默认
const tplReset = $("#tplReset");
if (tplReset) tplReset.onclick = () => {
  const inp = $("#cfgNameTpl");
  if (!inp) return;
  inp.value = "{date}_{platform}_{author}_{title}";
  syncNameUI();
  pushCfg({ name_tpl: inp.value });
  toast("已恢复默认命名模板");
};

// 常用页「文件名」旁边的「自定义…」：直达高级页的模板输入框
const nameCustom = $("#nameCustom");
if (nameCustom) nameCustom.onclick = () => {
  setPane(true);
  const inp = $("#cfgNameTpl");
  if (inp) { inp.focus({ preventScroll: true }); inp.scrollIntoView({ block: "nearest" }); }
};

// Cookie 文件：用系统「选择文件」对话框，不用手打路径
const pickCookies = $("#pickCookies");
if (pickCookies) pickCookies.onclick = async () => {
  const inp = $("#cfgCookies");
  pickCookies.disabled = true;
  pickCookies.textContent = "对话框已打开…";
  let r = null;
  try { r = await post("/api/pickfile", { path: (inp && inp.value.trim()) || "" }); } catch (e) {}
  pickCookies.disabled = false;
  pickCookies.textContent = "选择文件";
  if (!r || !r.ok || !r.path) {
    if (r && r.error) toast(r.error, 3200);
    return;
  }
  if (inp) inp.value = r.path;
  await pushCfg({ cookies_file: r.path });
  toast("已选择 Cookie 文件");
};

// 常驻后台：改完立刻存，并当场告诉桌面壳（关窗口缩托盘还是退出）
const bgEl = $("#cfgBackground");
if (bgEl) bgEl.addEventListener("change", () => {
  const on = bgEl.checked;
  // 手动改了常驻后台，就把「上次记住的关窗选择」清掉：以后按新偏好来，有任务再问
  pushCfg(on ? { background: true } : { background: false, close_action: "" });
  if (window.appControls && typeof window.appControls.setBackground === "function") {
    window.appControls.setBackground(on);
  }
  syncQuitHint();
  toast(on ? "已开启常驻后台：关窗口后会缩到托盘继续下载"
           : "已关闭常驻后台：关窗口即退出", 3200);
});

// 浏览器模式（没有桌面壳）也把「窗口是不是最小化了」告诉服务端，方便挑更新时机
document.addEventListener("visibilitychange", () => {
  if (window.appControls && typeof window.appControls.setBackground === "function") return;
  try {
    fetch("/api/winstate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ hidden: document.hidden }),
    }).catch(() => {});
  } catch (e) {}
});

// 文本框：停手一会儿再存，别把打了一半的路径建成文件夹
["#cfgCookies"].forEach((sel) => {
  const el = $(sel);
  if (!el) return;
  const key = { "#cfgCookies": "cookies_file" }[sel];
  el.addEventListener("input", () => cfgLater(key, { [key]: el.value.trim() }, 600));
});
const outEl = $("#cfgOut");
if (outEl) outEl.addEventListener("change", () => pushCfg({ out_dir: outEl.value.trim() }));
const tplEl = $("#cfgNameTpl");
if (tplEl) tplEl.addEventListener("input", () => cfgLater("name_tpl", nameTplNow(), 600));
const preEl = $("#cfgNamePre");
if (preEl) preEl.addEventListener("change", () => pushCfg(nameTplNow()));

$("#saveCfg").onclick = async () => {
  Object.keys(cfgTimers).forEach((k) => clearTimeout(cfgTimers[k]));
  const r = await post("/api/config", collectCfg());
  if (r.ok) { cfg = r.config; closeAllDrawers(); }
  else toast(r.error || "保存失败", 3600);
};

$("#clearBtn").onclick = () => {
  const btn = $("#clearBtn");
  armedClick(btn, "再点一次确认", async () => {
    const onlyError = taskFilter === "error";
    try {
      const r = await post("/api/clear", onlyError ? { only: "error" } : {});
      if (!r.ok) { toast(r.error || "没能清理任务记录，稍后再试"); return; }
      if (!r.count) { toast("没有可清理的记录"); return; }
      toast(onlyError ? `已清空 ${r.count} 条失败记录` : `已清空 ${r.count} 条已结束记录`);
      // 失败清空了就别把人留在空的「失败」页上
      if (onlyError) setFilter("all");
      await poll();
    } catch (e) { toast("连不上下载器，稍后再试"); }
  }, () => { if (lastTasks.length) renderStats(lastTasks); });
};

$("#resumeAll").onclick = async () => {
  const btn = $("#resumeAll");
  btn.disabled = true;
  try {
    const r = await post("/api/resume_all", {});
    if (!r.ok) { toast(r.error || "没能继续下载，稍后再试"); return; }
    toast(r.count ? `已继续 ${r.count} 条任务` : "没有暂停中的任务");
    await poll();
  } catch (e) { toast("连不上下载器，稍后再试"); }
  finally { btn.disabled = false; }
};

$("#pauseAll").onclick = async () => {
  try {
    const r = await post("/api/pause_all", {});
    if (!r.ok) { toast(r.error || "没能暂停，稍后再试"); return; }
    toast(r.count
      ? `已暂停 ${r.count} 条，进度已保留；下次打开软件点「继续全部」接着下`
      : "没有正在下载的任务", 4200);
    await poll();
  } catch (e) { toast("连不上下载器，稍后再试"); }
};

$("#cancelAll").onclick = () => {
  // 任何筛选下都能按：按钮一直在，任务是不是在下跟当前看哪一档无关
  const btn = $("#cancelAll");
  armedClick(btn, "再点一次确认", async () => {
    btn.textContent = "取消进行中";
    try {
      const r = await post("/api/cancel_all", {});
      if (!r.ok) { toast(r.error || "没能取消下载，稍后再试"); return; }
      toast(r.count ? `已取消 ${r.count} 条` : "没有可取消的任务");
      await poll();
    } catch (e) { toast("连不上下载器，稍后再试"); }
  }, () => { btn.textContent = "取消进行中"; });
};

const touchOnly = window.matchMedia("(hover: none)").matches;
if (window.innerWidth < 620) {
  input.setAttribute("placeholder", touchOnly ? "长按粘贴链接，自动开始下载" : "贴链接，贴完就下");
}
// 打开软件就能直接 Ctrl+V，不用先点输入框（触屏不自动聚焦，免得键盘弹出来）
if (!touchOnly) setTimeout(() => input.focus(), 80);

$("#autoPaste").checked = autoPaste;
renderDetected([]);
autoGrow();
poll();
// 窗口最小化 / 切到后台时不刷，省点 CPU；间隔跟着任务状态变（见 poll 里的 pollGap）
let pollTimer = 0;
(function schedulePoll() {
  clearTimeout(pollTimer);
  pollTimer = setTimeout(async () => {
    if (!document.hidden) await poll();
    schedulePoll();
  }, pollGap);
})();
document.addEventListener("visibilitychange", () => { if (!document.hidden) poll(); });
setFilter(taskFilter);
// 更新检查交给后端（启动后几秒自己查，之后定期查）。前端只在设置里显示状态，
// 不再自己发一次请求——两处都查等于把同一个 GitHub 接口打两遍。
// 只有账号面板 / 安装引导开着的时候才轮询登录态，其余时候（首页横幅已按状态显示）不用每秒问
setInterval(() => {
  const acct = $("#acctDrawer"), guide = $("#extGuide");
  if ((acct && acct.classList.contains("on")) ||
      (guide && guide.classList.contains("on"))) loadLogins();
}, 1500);

/* ================= 链接下载 / 搜歌 切换 ================= */
// 每次打开都从主下载页开始。这软件九成时间是在粘链接，不该因为上次退出时停在
// 搜索页，就一开屏对着搜索框。下面切换时仍照记 tabMode，将来要恢复「回到上次
// 那一屏」也有据可查。
let tabMode = "video";
let tabTimers = [];
let tabSeq = 0;
const reduceMotion = () =>
  window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/* 把面板上的动画痕迹彻底抹掉：动画对象、类、行内样式全清。
   面板的基准状态就是「可见、不偏移」，清干净 = 一定看得见。 */
function resetPanel(el) {
  if (!el) return;
  try { el.getAnimations().forEach((a) => a.cancel()); } catch (e) {}
  el.classList.remove("tab-enter", "tab-leave");
  el.style.opacity = "";
  el.style.transform = "";
  el.style.willChange = "";
}

/* 只给「新面板」做淡入。绝不给面板做「淡出到透明」：那类动画一旦被取消/
   丢帧，元素会卡在 opacity:0 的末帧上——位置还占着，内容却画不出来，
   用户看到的就是「整块空了、反复切换也不回来」。基准状态可见才安全。 */
function animatePanelIn(el) {
  if (!el) return;
  resetPanel(el);
  try {
    const a = el.animate(
      [{ opacity: 0, transform: "translate3d(0, 6px, 0)" },
       { opacity: 1, transform: "translate3d(0, 0, 0)" }],
      { duration: 200, easing: "cubic-bezier(.22, .86, .28, 1)", fill: "none" }
    );
    // 播完就撤掉，别让合成层和动画对象一直挂在这个面板上
    a.onfinish = () => resetPanel(el);
    a.oncancel = () => { el.style.opacity = ""; el.style.transform = ""; };
  } catch (e) {
    // 老浏览器没有 Web Animations：靠 CSS 类，同样只影响入场
    el.classList.add("tab-enter");
    setTimeout(() => el.classList.remove("tab-enter"), 260);
  }
}
const TAB_PANELS = { video: "#composer", music: "#musicPanel", creator: "#creatorPanel" };
function clearTabAnim() {
  tabSeq++;
  tabTimers.forEach(clearTimeout);
  tabTimers = [];
  document.body.classList.remove("tab-switching");
  Object.values(TAB_PANELS).forEach((s) => resetPanel($(s)));
}
function later(fn, ms) {
  const seq = tabSeq;
  tabTimers.push(setTimeout(() => { if (seq === tabSeq) fn(); }, ms));
}
function syncTabIndicator(m) {
  const tabs = $("#tabs");
  const active = tabs && tabs.querySelector('.tab[data-tab="' + m + '"]');
  if (!tabs || !active) return;
  const tr = tabs.getBoundingClientRect();
  const ar = active.getBoundingClientRect();
  tabs.style.setProperty("--tab-x", Math.round(ar.left - tr.left) + "px");
  // CSS 里下划线是固定 60px 基准宽度，用 scaleX 校准到实际标签宽度：
  // 只动 transform，不再每帧改 width 触发布局。
  tabs.style.setProperty("--tab-scale", (ar.width / 60).toFixed(4));
}

function applyTab(m, instant) {
  const panels = {};
  Object.keys(TAB_PANELS).forEach((k) => { panels[k] = $(TAB_PANELS[k]); });
  const was = tabMode;
  const hadAny = Object.values(panels).some((e) => e && !e.hidden);

  // 按钮和下滑线先动，视觉上先给反馈；面板内容随后再换
  tabMode = m;
  localStorage.setItem("tabMode", m);
  document.querySelectorAll("#tabs .tab").forEach((b) => {
    const on = b.dataset.tab === m;
    b.classList.toggle("on", on);
    b.setAttribute("aria-selected", on ? "true" : "false");
  });
  syncTabIndicator(m);
  clearTabAnim();

  const animate = !instant && !reduceMotion() && hadAny && was !== m;

  const focusIn = () => {
    if (m === "music") {
      const q = $("#mQuery");
      if (q) q.focus();
    } else if (m === "creator") {
      const q = $("#cQuery");
      if (q) q.focus();
    } else if (!touchOnly && input) {
      input.focus();
    }
  };

  // 显隐一次到位，中间不再有「旧面板淡出、105ms 后才换」的窗口期。
  // 换面板的那一帧就是终态，任何一步被打断都不会留下看不见的面板。
  document.body.classList.toggle("tab-music", m === "music");
  document.body.classList.toggle("tab-creator", m === "creator");
  Object.keys(panels).forEach((k) => {
    if (panels[k]) panels[k].hidden = k !== m;
  });
  const inEl = panels[m];

  if (!animate) {
    resetPanel(inEl);
    if (m !== "video") later(focusIn, 60);
    else focusIn();
    return;
  }

  // 只在真正有动画时关掉面板二次模糊，动画结束立刻恢复
  document.body.classList.add("tab-switching");
  animatePanelIn(inEl);
  later(() => {
    document.body.classList.remove("tab-switching");
    resetPanel(inEl);       // 兜底：动画没播完（被节流/掉帧）也不会留透明
    // 聚焦放到动画之后：聚焦会让浏览器重算一次布局，
    // 放在动画中间会挤掉一帧，看起来就是「卡一下」。
    focusIn();
  }, 230);
}

/* 自愈：切页动画在弱机器/后台窗口被节流时，极少数情况会把面板留在
   看不见的状态。窗口重新获得焦点时对一次账，不对就当场纠正——
   用户不用再点一下才恢复。 */
function healTabView() {
  const els = Object.values(TAB_PANELS).map((s) => $(s));
  const inEl = $(TAB_PANELS[tabMode] || TAB_PANELS.video);
  if (!inEl) return;
  let bad = inEl.hidden;
  try {
    // 阈值放低：0 才是「卡死」，正常淡入中途的 0.3~0.9 不该被误判
    bad = bad || parseFloat(getComputedStyle(inEl).opacity) < 0.6;
  } catch (e) {}
  if (!bad) return;
  els.forEach(resetPanel);
  document.body.classList.toggle("tab-music", tabMode === "music");
  document.body.classList.toggle("tab-creator", tabMode === "creator");
  Object.keys(TAB_PANELS).forEach((k) => {
    const el = $(TAB_PANELS[k]);
    if (el) el.hidden = k !== tabMode;
  });
  document.body.classList.remove("tab-switching");
  // 强制一次重排，把合成层里的旧帧丢掉
  void inEl.offsetWidth;
}
/* 让下划线「瞬间就位」：挂 no-anim 关掉那 0.3s 滑动，设好变量后强制
   重排一次把位置写进合成层，下一帧再摘掉。只用于切窗口/改尺寸这种
   不是用户在点标签的场合——那种时候滑动是多余的一跳。 */
function snapTabIndicator() {
  const tabs = $("#tabs");
  if (!tabs) return;
  tabs.classList.add("no-anim");
  syncTabIndicator(tabMode);
  // 同步读一次布局，确保 no-anim 与新的 --tab-x 在同一帧生效
  void tabs.offsetWidth;
  requestAnimationFrame(() => tabs.classList.remove("no-anim"));
}
window.addEventListener("focus", () => { snapTabIndicator(); setTimeout(healTabView, 120); });
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) { snapTabIndicator(); setTimeout(healTabView, 120); }
});

document.querySelectorAll("#tabs .tab").forEach((b) => {
  b.addEventListener("click", () => applyTab(b.dataset.tab));
});
window.addEventListener("resize", snapTabIndicator);

/* 页面刚加载时把标签状态对齐一次。以前只有点标签才设 body.tab-music 和
   面板显隐，于是「上次停在搜索、这次打开」会出现下划线在链接下载、面板却是
   空的错位。这里同步好，不播动画、不改焦点（别抢走刚打开的初始聚焦）。 */
(function initTabView() {
  document.body.classList.toggle("tab-music", tabMode === "music");
  document.body.classList.toggle("tab-creator", tabMode === "creator");
  Object.keys(TAB_PANELS).forEach((k) => {
    const el = $(TAB_PANELS[k]);
    if (el) el.hidden = k !== tabMode;
  });
  document.querySelectorAll("#tabs .tab").forEach((b) => {
    const on = b.dataset.tab === tabMode;
    b.classList.toggle("on", on);
    b.setAttribute("aria-selected", on ? "true" : "false");
  });
  snapTabIndicator();
})();

/* ================= 搜歌：一次问三个平台 ================= */
let mPlat = localStorage.getItem("mPlat") || "all";
let mItems = [];
// 搜名字时顺手匹配到的博主主页卡片（点进去就是「合集 / 主页」里 TA 的全部作品）
let mCreators = [];
let mCreatorSeq = 0;
// 空列表时说什么：平常是「换个关键词」，单源连不上时换成具体原因
let mEmptyText = "";
let mSel = new Set();
let searchRound = 0;

/* 搜索结果 ↔ 下载任务的对应关系。
   key = 平台|歌曲ID，这样换一批结果、同一个歌再搜一次，状态都认得。
   mTask 里存 { tid, t }：t 是最近一次看到的任务快照，
   任务被「清空已完成」清走后，靠它还能继续显示「已下好」。 */
const mTask = new Map();
const mNote = new Map();     // 一次性提示，比如「这条以前下过了」

function mkey(s) {
  return (s && s.platform ? s.platform : "") + "|" + (s && s.id ? s.id : "");
}

/* 音乐的链接模板要跟后端一致，才能拿链接反查任务 */
const MUSIC_URL_TPL = {
  netease: "https://music.163.com/song?id=%s",
  qqmusic: "https://y.qq.com/n/ryqq/songDetail/%s",
  kugou: "https://www.kugou.com/song/#hash=%s",
};
function musicUrlOf(s) {
  const tpl = s ? MUSIC_URL_TPL[s.platform] : "";
  return (tpl && s.id) ? tpl.replace("%s", s.id) : "";
}

const PLAT_NAME = { all: "全网", netease: "网易云", qqmusic: "QQ音乐", kugou: "酷狗", bili: "B站", youtube: "YouTube" };
const MUSIC_PLATS = ["netease", "qqmusic", "kugou"];   // 能搜歌、也能试听的平台
// 默认「全部」：一个框什么都搜，具体走哪条路由关键词自己决定
// （搜「火烧的音效」就该出音效，而不是拿视频糊一脸）
const MODES = ["all", "music", "sfx", "video", "movie", "book"];
let mMode = (() => {
  const v = localStorage.getItem("mMode2");
  return MODES.indexOf(v) >= 0 ? v : "all";
})();
// 本轮实际搜的是哪一类：选「全部」时由后端识别后写进来，
// 结果卡片、来源统计都按它判断，而不是按按钮上那个「全部」
let lastMode = "video";
// 电子书筛选：格式 / 年代 / 语言。空串 = 不限。换筛选就重搜。
let bookFilter = { fmt: "", year: "", lang: "" };
let vPlat = "all";        // all 或某个来源 id

/* 记住这次搜的是什么。关软件、更新重启之后再打开，搜索词和档位还在，
   列表自己回来——不然一睁眼对着空白输入框，会以为刚才看的东西都没了。 */
function rememberSearch(q) {
  try {
    localStorage.setItem("vdlLastSearch", JSON.stringify({
      q: q, mode: mMode, plat: mPlat, at: Date.now(),
    }));
  } catch (e) {}
}

function restoreSearch() {
  let s = null;
  try { s = JSON.parse(localStorage.getItem("vdlLastSearch") || "null"); } catch (e) {}
  if (!s || !s.q) return;
  // 半年前的旧词就别自动搜了，用户早忘了自己搜过什么，白占一次网络
  if (Date.now() - (s.at || 0) > 12 * 3600 * 1000) return;
  const box = $("#mQuery");
  if (box && !box.value.trim()) box.value = s.q;
  if (MODES.indexOf(s.mode) >= 0) mMode = s.mode;
  if (s.plat) mPlat = s.plat;
  syncModeUI();
  // 晚一点再搜：先让界面画出来，别一打开就是一片空白加转圈
  setTimeout(() => { if (tabMode === "music") musicSearch(s.q); }, 900);
}

/* 聚合搜索：来源清单、资源站入口都由后端下发；
   慢源在后台跑完后，前端拿 token 分批把结果补进来。 */
let vSources = [];
let vSites = [];
let vCustomSites = [];
let vCustomSources = [];
let vCmsSources = [];        // 影视接口（type=cms），带探活状态
let vToken = "";
let vPulls = 0;
let vPullTimer = null;
let vLastQuery = "";

function applyPlat(p) {
  mPlat = p;
  localStorage.setItem("mPlat", p);
  document.querySelectorAll("#mPlats .plat").forEach((b) => {
    b.classList.toggle("on", b.dataset.p === p);
  });
}

// 音效搜空了该说什么：既别猜"你词写错了"，也别把站名抛给用户
const SFX_EMPTY = "没搜到。换个说法：雨声 / rain / 掌声 / applause";

// 几个来源的引导语：没关键词时告诉用户该搜什么
const SOURCE_GUIDE = {
  all: "想找什么直接说：歌名、音效、视频素材、书名都行，我来判断",
  music: "输入歌名或歌手开始搜",
  sfx: "输入音效名：雨声、掌声、关门、转场…中英文都行",
  video: "输入关键词找视频素材（解说、运镜、混剪…）",
  movie: "输入片名开始搜",
  book: "输入书名或作者：三体、余华、百年孤独…",
};

// 把上一轮的结果整个清掉。
// 换来源、换平台、清空搜索框时都要走这儿：
// 留着旧的计数和旧的列表，界面就会说「共 24 条」而下面空空，
// 或者列表里还是别的来源的东西。
function resetResults() {
  ++searchRound;
  $("#mGo").disabled = false;
  mItems = [];
  mEmptyText = "";
  mSel.clear();
  syncMusicSel();
  // 上一轮的「可能是这个博主」卡片和还在路上的那次查询一起作废
  mCreators = [];
  ++mCreatorSeq;
  renderMCreators();
  const box = $("#mResults");
  if (box) box.innerHTML = "";
  const hint = $("#mHint");
  if (hint) hint.textContent = "";
  // 上一轮的来源状态、还没拉完的补齐结果也一起作废
  const sh = $("#vSrcHint");
  if (sh) { sh.innerHTML = ""; sh.hidden = true; }
  clearTimeout(vPullTimer);
  vToken = "";
}

/* ---------------- 搜过的别重搜：同一组「类别 + 来源 + 关键词」只打一次网络 ----------------
   切到音乐、再切回全部，关键词一个字没改，搜的还是同一件事；
   再打一遍接口纯属白等几秒。上一批结果就留在内存里，切回来直接摆上去。
   点「搜索」按钮或按回车是明确要重来，走正常请求，不走这儿。
   空的 / 报错的结果不缓存 —— 那种本来就该再试一次。 */
const searchCache = new Map();
const SEARCH_CACHE_MAX = 18;
let searchCacheKey = "";        // 当前这屏结果属于哪个 key（慢源补结果时也写回这里）

function searchKeyOf(q) {
  // 类别 + 视频来源 + 音乐平台 + 关键词，四样都算数：
  // 「全部」搜出歌时平台行也会冒出来，点网易云跟点 QQ音乐 不是一回事，
  // 这四样一样才算「同一屏结果」。
  // 用 JSON 数组而不是 "|" 拼接：关键词里带 "|" 时，拼接会把两组不同的
  // 条件撞成同一个 key，切过去就会看到别人的搜索结果（属性测试抓到过）。
  const bf = mMode === "book"
    ? [bookFilter.fmt, bookFilter.year, bookFilter.lang] : [];
  return JSON.stringify([mMode, vPlat, mPlat, q, bf]);
}

function cachePut(key) {
  if (!key || !mItems.length) return;
  const sh = $("#vSrcHint");
  searchCache.delete(key);      // 重新塞进去 = 挪到队尾，最近用过的留下
  searchCache.set(key, {
    items: mItems.slice(),
    lastMode: lastMode,
    emptyText: mEmptyText,
    creators: mCreators.slice(),
    hint: ($("#mHint") || {}).textContent || "",
    srcHint: sh ? { html: sh.innerHTML, hidden: sh.hidden } : null,
  });
  while (searchCache.size > SEARCH_CACHE_MAX) {
    searchCache.delete(searchCache.keys().next().value);
  }
}

// 有现成的就整屏摆回来，返回 true；没有返回 false 让调用方去真搜
function cacheUse(q) {
  const key = searchKeyOf(q);
  const ent = searchCache.get(key);
  if (!ent || !ent.items.length) return false;
  searchCache.delete(key);
  searchCache.set(key, ent);
  resetResults();
  mItems = ent.items.slice();
  lastMode = ent.lastMode;
  mEmptyText = ent.emptyText;
  searchCacheKey = key;
  mCreators = (ent.creators || []).slice();
  ++mCreatorSeq;
  renderMCreators();
  renderMusic();
  applyResultUI(ent.lastMode);
  const hint = $("#mHint");
  // 缓存里可能存着「还在补…」——那是当初还在等慢源时写的。
  // 现在拿回来的是一份已经定格的快照，别再挂着这句话骗人。
  if (hint) hint.textContent = (ent.hint || "").replace(/，还在补…$/, "");
  const sh = $("#vSrcHint");
  if (sh) {
    const stale = !ent.srcHint || (ent.srcHint.html || "").indexOf("还在找") >= 0;
    sh.innerHTML = stale ? "" : ent.srcHint.html;
    sh.hidden = stale ? true : ent.srcHint.hidden;
  }
  return true;
}

document.querySelectorAll("#mPlats .plat").forEach((b) => {
  b.onclick = () => {
    applyPlat(b.dataset.p);
    const q = $("#mQuery").value.trim();
    if (q && cacheUse(q)) return;     // 这个平台刚才搜过，结果还在
    resetResults();
    if (q) musicSearch(q);      // 换平台直接重搜
  };
});
applyPlat(mPlat);

function syncModeUI() {
  document.querySelectorAll("#mSrc .plat").forEach((x) => {
    x.classList.toggle("on", x.dataset.s === mMode);
  });
  const plats = $("#mPlats");
  if (plats) plats.hidden = mMode !== "music";
  // 电子书筛选条只在「电子书」档出现
  const bf = $("#bookFilter");
  if (bf) bf.hidden = mMode !== "book";
  applySourceUI();
  // 源按钮和「去这些站搜」都跟模式走：音效页只该看到音效站
  renderSources(vSources);
  renderSites();
  const q = $("#mQuery");
  if (q) {
    q.placeholder = mMode === "all" ? "想找什么：歌名、电影、音效、视频素材、书名…"
      : mMode === "sfx" ? "音效名：雨声 / rain / whoosh"
      : mMode === "video" ? "视频关键词：电影解说、运镜、猫咪…"
      : mMode === "movie" ? "片名：哪吒、流浪地球、三体…"
      : mMode === "book" ? "书名 / 作者：三体、余华…"
      : "歌名、歌手";
  }
  const mic = $("#mRec");
  if (mic) mic.hidden = mMode !== "music";
}

document.querySelectorAll("#mSrc .plat").forEach((b) => {
  b.onclick = () => {
    if (b.dataset.s === mMode) {
      // 点的是当前这一档：什么都没变，更不该重搜一遍
      if (!$("#mQuery").value.trim()) $("#mHint").textContent = SOURCE_GUIDE[mMode] || "";
      return;
    }
    mMode = b.dataset.s;
    localStorage.setItem("mMode2", mMode);
    syncModeUI();
    // 识曲只在音乐来源下有入口：认出来的是歌，跟搜片名不是一回事
    if (mMode !== "music") recOpen(false);
    const q = $("#mQuery").value.trim();
    // 这一档刚才搜过、关键词也没改：直接摆回来，不再打网络
    if (q && cacheUse(q)) return;
    // 换来源就是换一套东西，旧的计数、旧的列表、旧的提示都得清掉。
    // 不清就会出现「上面写着共 24 条，下面却是另一个来源的空列表」。
    resetResults();
    if (q) musicSearch(q);
    else $("#mHint").textContent = SOURCE_GUIDE[mMode] || "";
  };
});
// 电子书筛选：同一组里互斥，点完立刻用当前关键词重搜
document.querySelectorAll("#bookFilter .bf").forEach((b) => {
  b.onclick = () => {
    const k = b.dataset.k, v = b.dataset.v || "";
    if (bookFilter[k] === v) return;
    bookFilter[k] = v;
    document.querySelectorAll('#bookFilter .bf[data-k="' + k + '"]').forEach((x) => {
      x.classList.toggle("on", x === b);
    });
    const q = $("#mQuery").value.trim();
    if (q) musicSearch(q);
  };
});

syncModeUI();   // 启动时按上次用的模式摆好界面

/* ---------------- 多来源聚合 ---------------- */
// 音效和视频都是「多来源聚合」，很多地方要一起判断
function isAggMode() {
  return mMode !== "music" && mMode !== "movie";
}

function applySourceUI() {
  // 第二排是「来源」，只有类型选到视频才可能出现（电子书那一家不够挑，见 renderSources）。
  // 「全部」本身就是全类型全来源，再摆一排「全部来源 + 各种站」等于把同一个问题问两遍；
  // 音乐有自己的平台行；音效是"找到这个声音"，语音效站名对用户没意义。
  if (mMode === "video") return;      // 由 renderSources 按来源数量决定显不显示
  vPlat = "all";
  ["#mVPlats", "#vSites"].forEach((sel) => {
    const el = $(sel);
    if (el) { el.hidden = true; if (sel === "#mVPlats") el.innerHTML = ""; }
  });
  const sh = $("#vSrcHint");
  if (sh) { sh.hidden = true; sh.innerHTML = ""; }
  const bar = $("#siteBar");
  if (bar) bar.hidden = true;
}

function sourceName(id) {
  const s = vSources.find((x) => x.id === id);
  return s ? s.name : (PLAT_NAME[id] || id);
}

function renderSources(list) {
  vSources = list || [];
  const box = $("#mVPlats");
  if (!box) return;
  // 只有「视频」这一档需要选来源：B站 / Mixkit / YouTube 各搜各的，用户可能只想问一家。
  // 其余档位没有这一排——「全部」等于全都要，音乐有自己的平台行，音效不分站，电子书只有一家。
  if (mMode !== "video") { box.innerHTML = ""; box.hidden = true; vPlat = "all"; return; }
  const mine = vSources.filter((x) => (x.kind || "video") === "video");
  // 只剩一家时也没得挑，摆出来只是多一行噪音
  if (mine.length < 2) { box.innerHTML = ""; box.hidden = true; vPlat = "all"; return; }
  if (vPlat !== "all" && !mine.some((x) => x.id === vPlat)) vPlat = "all";
  box.innerHTML = '<span class="platlab">来源</span>' +
    '<button class="plat' + (vPlat === "all" ? " on" : "") +
    '" data-p="all">全部视频源</button>' +
    mine.map((s) => '<button class="plat' + (vPlat === s.id ? " on" : "") +
      '" data-p="' + esc(s.id) + '" title="' +
      esc((s.note || "") + (s.slow ? "（点它才单独搜）" : "")) + '">' +
      esc(s.name) + "</button>").join("");
  box.hidden = false;
  box.querySelectorAll(".plat").forEach((b) => {
    b.onclick = () => {
      vPlat = b.dataset.p;
      box.querySelectorAll(".plat").forEach((x) => x.classList.toggle("on", x === b));
      resetResults();
      const q = $("#mQuery").value.trim();
      if (q) musicSearch(q);
    };
  });
}

function renderSites() {
  const box = $("#vSiteChips");
  if (!box) return;
  // 音效页不摆站：想搜什么直接打名字，后台一起问
  if (mMode === "sfx") { box.innerHTML = ""; return; }
  // 自己接的 JSON 接口也列在这儿，一个地方管增删
  const extras = vCustomSources.map((s) => ({
    id: "src:" + s.name, name: s.name + " · 接口",
    tip: "自己接的第三方接口，点一下直接用它搜", custom: true, isSource: true,
  }));
  // 视频页别塞音效站和书站；电子书页只留书站；「全部」才都摊开
  const all = vSites.filter((s) => {
    const k = s.kind || "video";
    if (mMode === "all") return true;
    if (mMode === "book") return k === "book";
    return k !== "audio" && k !== "book";
  }).concat(extras);
  box.innerHTML = all.map((s) =>
    '<button class="site-chip" data-id="' + esc(s.id) + '" data-name="' + esc(s.name) +
    '" data-src="' + (s.isSource ? "1" : "0") + '" title="' + esc(s.tip || "") + '">' +
    esc(s.name) +
    (s.custom ? '<span class="x" data-del="' + esc(s.isSource ? s.name.replace(/ · 接口$/, "") : s.name) + '">×</span>' : "") +
    "</button>").join("");
  box.querySelectorAll(".site-chip").forEach((el) => {
    el.onclick = async (e) => {
      const del = e.target.dataset ? e.target.dataset.del : undefined;
      if (del !== undefined) {
        e.stopPropagation();
        if (el.dataset.src === "1") {
          const next = vCustomSources.filter((x) => x.name !== del);
          const r = await post("/api/config", { custom_sources: next });
          if (r.ok) vCustomSources = next;
        } else {
          const next = vCustomSites.filter((x) => x.name !== del);
          const r = await post("/api/config", { custom_sites: next });
          if (r.ok) vCustomSites = next;
        }
        toast("已移除");
        await initAggregate();
        return;
      }
      if (el.dataset.src === "1") {
        const name = el.dataset.name.replace(/ · 接口$/, "");
        const target = Array.from($("#mVPlats").querySelectorAll(".plat"))
          .find((b) => b.textContent === name);
        if (target) target.click();
        else toast("这个接口还没加载好，稍等一下");
        return;
      }
      const q = $("#mQuery").value.trim() || vLastQuery;
      if (!q) { toast("先输入关键词"); $("#mQuery").focus(); return; }
      const r = await post("/api/search/open_site", { id: el.dataset.id, q });
      if (!r.ok) toast(r.error || "打不开这个站");
    };
  });
}

function renderSourceHint(r) {
  const box = $("#vSrcHint");
  if (!box) return;
  // 音效不分站、电子书只有一家，都没必要报「哪家搜到几条」
  if (!isAggMode() || lastMode === "sfx" || lastMode === "book") {
    box.hidden = true; return;
  }
  // 只挑了一家时，这条统计没有意义（下面只会是这一家的东西）
  if (vPlat !== "all") { box.hidden = true; box.innerHTML = ""; return; }
  const known = new Map((r.sources || []).map((s) => [s.id, s]));
  const ids = (r.sources || []).map((s) => s.id).concat(r.pending || []);
  const parts = [];
  ids.forEach((id) => {
    const s = known.get(id);
    if (!s) { parts.push(esc(sourceName(id)) + " 还在找…"); return; }
    if (s.state === "ok" && s.count) parts.push("<b>" + esc(s.name) + "</b> " + s.count + " 条");
    else if (s.state === "fail") parts.push('<span class="bad" title="' + esc(s.msg) + '">' + esc(s.name) + " 没连上</span>");
    else if (s.state === "skip") parts.push('<span class="bad" title="' + esc(s.msg) + '">' + esc(s.name) + " 跳过</span>");
    else parts.push(esc(s.name) + " 0 条");
  });
  box.innerHTML = parts.join("　·　");
  box.hidden = !parts.length;
}

function scheduleMore(r) {
  clearTimeout(vPullTimer);
  if (r.done || !r.token || !(r.pending || []).length) { vToken = ""; return; }
  vToken = r.token;
  vPulls = 0;
  vPullTimer = setTimeout(pullMore, 2200);
}

async function pullMore() {
  if (!vToken || !isAggMode()) return;
  // 记住这一次是替哪一轮搜索补结果。等网络回来的时候，用户可能已经
  // 换了来源、换了档（音效/视频/电影），或者又搜了一次——那时 vToken
  // 早换了，这份旧结果必须丢掉，否则会把上一批 B站 / Mixkit 的东西
  // 画到「YouTube」「电影」的列表里，看着就像分类乱了。
  const tok = vToken;
  const round = searchRound;
  vPulls++;
  try {
    const r = await fetch("/api/search/more?token=" + encodeURIComponent(tok))
      .then((x) => x.json());
    if (round !== searchRound || tok !== vToken || !isAggMode()) return;
    if (!r.ok) { vToken = ""; return; }
    mItems = r.items || [];
    // 慢源补完还是空：把后端给的失败原因留着，别又变回「换个关键词」——
    // 唯一的图书源没连上时，那句话只会让人以为自己搜错了
    mEmptyText = singleSourceProblem(r);
    renderMusic();
    renderSourceHint(r);
    if (mMode === "sfx") {
      if (mItems.length) {
        $("#mHint").textContent = `找到 ${mItems.length} 条` + (r.done ? "" : "，还在补…");
      } else if (r.done) {
        $("#mHint").textContent = SFX_EMPTY;
      }
    } else if (!mItems.length) {
      $("#mHint").textContent = mEmptyText || "没搜到，换个关键词或换个来源";
    }
    cachePut(searchCacheKey);      // 慢源这批补上了，缓存跟着更新，切回来别再漏
    if (!r.done && vPulls < 8) vPullTimer = setTimeout(pullMore, 2200);
    else vToken = "";
  } catch (e) {
    if (round === searchRound && tok === vToken) vToken = "";
  }
}

async function initAggregate() {
  try {
    const r = await fetch("/api/search/sources").then((x) => x.json());
    if (!r.ok) return;
    vCustomSites = (r.custom_sites || []).slice();
    vCustomSources = (r.custom_sources || []).slice();
    vCmsSources = (r.cms_sources || []).slice();
    renderSources(r.sources);
    vSites = r.sites || [];
    renderSites();
    applySourceUI();
    syncCmsSummary();
    if ($("#cmsDrawer")?.classList.contains("on")) renderCms();
  } catch (e) { /* 服务没起来就先按原来的静态按钮用 */ }
}

/* ---------- 影视接口（空壳）：自己不带片源，只对接用户填的苹果 CMS 地址 ---------- */
function cmsUrlKey(u) {
  return String(u || "").trim().replace(/\/+$/, "").toLowerCase();
}

function syncCmsSummary() {
  const el = $("#cmsSummary");
  if (!el) return;
  const n = vCmsSources.length;
  if (!n) { el.textContent = "接自己的接口，片源自己说了算"; return; }
  const cool = vCmsSources.filter((s) => s.cooling > 0).length;
  const off = vCmsSources.filter((s) => s.off).length;
  const bits = ["已接 " + n + " 个接口"];
  if (off) bits.push(off + " 个停用中");
  if (cool) bits.push(cool + " 个暂停中");
  el.textContent = bits.join(" · ");
}

function cmsSay(msg, kind) {
  const el = $("#cmsMsg");
  if (!el) return;
  el.textContent = msg || "";
  el.className = "cms-msg" + (kind ? " " + kind : "");
}

function cmsStatusText(s) {
  if (s.cooling > 0) return { cls: "cool", text: "连续失败，暂停中 · 还要 " + fmtDur(s.cooling) };
  if (s.fail > 0) return { cls: "bad", text: "上次失败 " + s.fail + " 次" + (s.error ? " · " + s.error : "") };
  if (s.ms) return { cls: "", text: "通 · " + s.ms + " ms" + (s.ok ? " · 已成功 " + s.ok + " 次" : "") };
  return { cls: "", text: "还没探过，点「探活」试试" };
}

function renderCms() {
  const box = $("#cmsList");
  if (!box) return;
  if (!vCmsSources.length) {
    box.innerHTML = '<div class="cms-empty">还没有接口，在下面填一个苹果 CMS V10 地址就能接上</div>';
    return;
  }
  box.innerHTML = vCmsSources.map((s) => {
    const st = cmsStatusText(s);
    const dot = s.cooling > 0 ? "cool" : (s.fail > 0 ? "bad" : (s.ms ? "ok" : ""));
    return '<div class="cms-row' + (s.off ? " off" : "") + '" data-id="' + esc(s.id) + '">'
      + '<span class="cms-dot ' + dot + '"></span>'
      + '<div class="cms-body">'
      + '<div class="cms-name"><b>' + esc(s.name) + "</b>"
      + (s.off ? "<i>已停用</i>" : "") + "</div>"
      + '<div class="cms-url" title="' + esc(s.url) + '">' + esc(s.url) + "</div>"
      + '<div class="cms-st ' + st.cls + '">' + esc(st.text) + "</div>"
      + "</div>"
      + '<div class="cms-acts">'
      + '<button type="button" class="cms-act" data-act="probe">探活</button>'
      + '<button type="button" class="cms-act' + (s.off ? "" : " on") + '" data-act="toggle">'
      + (s.off ? "启用" : "停用") + "</button>"
      + '<button type="button" class="cms-act del" data-act="del">删</button>'
      + "</div></div>";
  }).join("");
  box.querySelectorAll("[data-act]").forEach((b) => {
    b.onclick = () => cmsRowAction(b.closest(".cms-row"), b.dataset.act, b);
  });
}

async function loadCms() {
  try {
    const r = await fetch("/api/search/sources").then((x) => x.json());
    if (r && r.ok) {
      vCmsSources = (r.cms_sources || []).slice();
      vCustomSources = (r.custom_sources || []).slice();
    }
  } catch (e) { /* 服务没起来就先显示旧的 */ }
  renderCms();
  syncCmsSummary();
}

async function cmsRowAction(row, act, btn) {
  if (!row) return;
  const id = row.dataset.id;
  const s = vCmsSources.find((x) => x.id === id);
  if (!s) return;
  const key = cmsUrlKey(s.url);

  if (act === "probe") {
    btn.disabled = true;
    btn.textContent = "探测中";
    cmsSay("正在连 " + s.url + " …");
    const r = await post("/api/cms/probe", { id: s.id, url: s.url });
    btn.disabled = false;
    btn.textContent = "探活";
    if (r.ok) cmsSay("通了 · " + r.ms + " ms · 这次搜到 " + r.count + " 条", "good");
    else cmsSay("没通：" + (r.error || "原因不明"), "bad");
    await loadCms();
    return;
  }

  const next = vCustomSources.map((x) => {
    if (cmsUrlKey(x.url) !== key) return x;
    if (act === "toggle") return Object.assign({}, x, { off: !s.off });
    return x;
  });
  if (act === "del") {
    const keep = vCustomSources.filter((x) => cmsUrlKey(x.url) !== key);
    const r = await post("/api/config", { custom_sources: keep });
    if (!r.ok) { cmsSay(r.error || "没删掉", "bad"); return; }
    if (r.config && r.config.custom_sources) vCustomSources = r.config.custom_sources;
    await loadCms();
    cmsSay("已删除 " + s.name);
    try { initAggregate(); } catch (e) {}
    return;
  }
  const r = await post("/api/config", { custom_sources: next });
  if (!r.ok) { cmsSay(r.error || "没保存上", "bad"); return; }
  await loadCms();
  cmsSay(s.off ? "已启用 " + s.name : "已停用 " + s.name + "（不再参与搜索）");
  try { initAggregate(); } catch (e) {}
}

async function cmsAdd() {
  const name = ($("#cmsName").value || "").trim().slice(0, 20);
  const url = ($("#cmsUrl").value || "").trim();
  if (!name) { cmsSay("给这个接口起个名字", "bad"); $("#cmsName").focus(); return; }
  if (!/^https?:\/\//i.test(url)) { cmsSay("地址要以 https:// 开头（就是接口根地址）", "bad"); $("#cmsUrl").focus(); return; }
  if (vCustomSources.some((x) => cmsUrlKey(x.url) === cmsUrlKey(url))) {
    cmsSay("这个地址已经加过了", "bad"); return;
  }
  if (vCustomSources.length >= 20) { cmsSay("最多 20 个接口，先删几个", "bad"); return; }
  const btn = $("#cmsAdd");
  btn.disabled = true;
  btn.textContent = "探活中…";
  cmsSay("先探一下这个地址能不能用…");
  const probe = await post("/api/cms/probe", { url });
  btn.disabled = false;
  btn.textContent = "添加并探活";
  if (!probe.ok) {
    cmsSay("这个地址没通：" + (probe.error || "原因不明") + "（可以再检查一下地址）", "bad");
    return;
  }
  const next = vCustomSources.concat([{ name, url, type: "cms", tip: "自己接的影视接口" }]);
  const r = await post("/api/config", { custom_sources: next });
  if (!r.ok) { cmsSay(r.error || "没保存上", "bad"); return; }
  $("#cmsName").value = "";
  $("#cmsUrl").value = "";
  await loadCms();
  // 刚保存完再探一次：这时有 id 了，探活结果能记在这个接口名下，
  // 列表里会显示「通 · N ms」，而不是「还没探过」
  const added = vCmsSources.find((x) => cmsUrlKey(x.url) === cmsUrlKey(url));
  if (added) {
    try { await post("/api/cms/probe", { id: added.id, url: added.url }); } catch (e) {}
    await loadCms();
  }
  cmsSay("已添加 " + name + " · " + probe.ms + " ms · 搜到 " + probe.count + " 条", "good");
  try { initAggregate(); } catch (e) {}
}

function cmsExport() {
  if (!vCmsSources.length) { cmsSay("还没有接口可以导出", "bad"); return; }
  const data = {
    v: 1, type: "vdl-cms",
    sources: vCmsSources.map((s) => ({ name: s.name, url: s.url })),
  };
  const text = JSON.stringify(data, null, 2);
  const done = () => {
    cmsSay("已复制订阅内容（" + vCmsSources.length + " 个接口），可以直接发给别人", "good");
  };
  try {
    navigator.clipboard.writeText(text).then(done).catch(() => {
      $("#cmsImportText").value = text;
      $("#cmsImportBox").hidden = false;
      cmsSay("浏览器不让写剪贴板，内容已经放进下面的框里，自己复制一下", "bad");
    });
  } catch (e) {
    $("#cmsImportText").value = text;
    $("#cmsImportBox").hidden = false;
  }
}

async function cmsImport() {
  const text = ($("#cmsImportText").value || "").trim();
  if (!text) { cmsSay("先把订阅内容粘进框里", "bad"); return; }
  const r = await post("/api/cms/import", { data: text });
  if (!r.ok) { cmsSay(r.error || "导入失败", "bad"); return; }
  $("#cmsImportText").value = "";
  $("#cmsImportBox").hidden = true;
  await loadCms();
  cmsSay("导入了 " + r.added + " 个" + (r.skipped ? "，跳过 " + r.skipped + " 个（重复或地址不对）" : ""),
    r.added ? "good" : "bad");
  try { initAggregate(); } catch (e) {}
}

function initCms() {
  if (!$("#cmsDrawer")) return;
  $("#openCms").onclick = async () => {
    showDrawer("#cmsDrawer", "#closeCms");
    cmsSay("");
    $("#cmsImportBox").hidden = true;
    const hb = $("#cmsHelpBox"), hbt = $("#cmsHelp");
    if (hb) hb.hidden = true;
    if (hbt) { hbt.textContent = "怎么获取"; hbt.setAttribute("aria-expanded", "false"); }
    await loadCms();
  };
  $("#closeCms").onclick = closeAllDrawers;
  $("#cmsDone").onclick = closeAllDrawers;
  $("#cmsAdd").onclick = cmsAdd;
  const helpBtn = $("#cmsHelp"), helpBox = $("#cmsHelpBox");
  if (helpBtn && helpBox) {
    helpBtn.onclick = () => {
      const open = helpBox.hidden;
      helpBox.hidden = !open;
      helpBtn.setAttribute("aria-expanded", open ? "true" : "false");
      helpBtn.textContent = open ? "收起" : "怎么获取";
    };
  }
  $("#cmsExport").onclick = cmsExport;
  $("#cmsImport").onclick = () => {
    const box = $("#cmsImportBox");
    box.hidden = !box.hidden;
    if (!box.hidden) $("#cmsImportText").focus();
    cmsSay("");
  };
  $("#cmsImportCancel").onclick = () => { $("#cmsImportBox").hidden = true; cmsSay(""); };
  $("#cmsImportOk").onclick = cmsImport;
  [$("#cmsName"), $("#cmsUrl")].forEach((el) => {
    if (!el) return;
    el.addEventListener("keydown", (e) => {
      if (e.key === "Enter") { e.preventDefault(); cmsAdd(); }
    });
  });
  $("#cmsSummary").textContent = vCmsSources.length
    ? "已接 " + vCmsSources.length + " 个接口" : "接自己的接口，片源自己说了算";
}

function initSiteBar() {
  const bar = $("#siteBar");
  if (!bar) return;
  const tip = $("#siteTip");
  const say = (t) => { if (tip) tip.textContent = t; };
  $("#vSiteAdd").onclick = () => { bar.hidden = !bar.hidden; say(""); if (!bar.hidden) $("#siteName").focus(); };
  $("#siteX").onclick = () => { bar.hidden = true; say(""); };
  $("#siteType").onchange = () => {
    const adv = $("#siteType").value === "source";
    $("#siteRoot").hidden = !adv;
    $("#siteFields").hidden = !adv;
    say(adv ? "接口要返回 JSON；{q} 会被换成关键词。字段映射填不下就留空，默认认 title / url / cover。" : "");
  };
  $("#siteSave").onclick = async () => {
    const name = $("#siteName").value.trim().slice(0, 20);
    const url = $("#siteUrl").value.trim();
    if (!name) { say("给网站起个名字"); return; }
    if (!/^https:\/\//.test(url) || url.indexOf("{q}") < 0) {
      say("地址要 https 开头，并把关键词的位置写成 {q}"); return;
    }
    if ($("#siteType").value === "source") {
      let fields = {};
      try { fields = JSON.parse($("#siteFields").value.trim() || "{}"); }
      catch (e) { say("字段映射要填 JSON，例如 {\"title\":\"name\",\"url\":\"link\"}"); return; }
      const next = vCustomSources.concat([{
        name, url, tip: "自己接的接口",
        root: $("#siteRoot").value.trim(), fields,
      }]).slice(-20);
      const r = await post("/api/config", { custom_sources: next });
      if (!r.ok) { say(r.error || "没保存上"); return; }
      vCustomSources = next;
    } else {
      const next = vCustomSites.concat([{ name, url, tip: "自己加的站点" }]).slice(-20);
      const r = await post("/api/config", { custom_sites: next });
      if (!r.ok) { say(r.error || "没保存上"); return; }
      vCustomSites = next;
    }
    $("#siteName").value = "";
    $("#siteUrl").value = "";
    bar.hidden = true;
    say("");
    searchCache.clear();          // 来源清单变了，旧结果不再算数
    await initAggregate();
    toast("加好了，重新搜一次就能用");
  };
}

initAggregate();
initSiteBar();
initCms();

function musicRow(s, i) {
  const on = mSel.has(i);
  // 音效没有歌手、专辑，也没有「1080p」这种东西；副标题写授权更要紧
  const isSfx = s.kind === "audio" && MUSIC_PLATS.indexOf(s.platform || "") < 0;
  // 封面统一用 span 装着 img：图没出来时占位还在，不会塌成一个空白
  // 视频封面是横图，用宽一点的框，不然 16:9 被裁成正方形只剩中间一小块
  // 音效没有像样的封面（波形图十张有八张空），与其摆一排灰框，
  // 不如让标题直接站到左边，一列排齐更利落
  const wide = s.kind === "video";
  const cov = isSfx ? ""
    : '<span class="cov' + (wide ? " w" : "") + '" data-p="' + esc(s.platform || "") + '">'
      + (s.cover ? '<img src="' + esc(imgUrl(s.cover)) + '" alt="" loading="lazy"'
        + ' onerror="this.remove()">' : "")
      + "</span>";
  const isBook = s.kind === "book";
  const sub = isSfx
    ? esc(s.desc || s.author || "")
    : isBook
      ? esc([s.author, s.desc].filter(Boolean).join(" · ") || "电子书")
    : esc(s.artist || s.author || "未知歌手") +
      (s.album ? " · " + esc(s.album) : "") +
      (s.hq ? " · 1080p" : "") +
      (s.kind === "audio" ? " · 预览音频" : "");
  // 来源由后端下发，加一个源不用回来改这张映射表。
  // 音效页不标「这声音来自哪个站」——一行一个声音就够了，站名是噪音。
  const sid = s.source || s.platform || "";
  const src = (sid && lastMode !== "sfx")
    ? '<span class="psrc" data-p="' + esc(sid) + '">' +
      esc(s.source_name || PLAT_NAME[sid] || sid) + "</span>"
    : "";
  // 试听按钮：音乐平台的歌走服务端解析；音效本身是直链，浏览器直接放
  const directAudio = s.kind === "audio" && /^https?:\/\//.test(s.download || "");
  const canPlay = directAudio ||
    (MUSIC_PLATS.indexOf(s.platform || "") >= 0 && s.kind !== "video");
  // 试听按钮里两个图标都放着，靠 class 切：正在放这首就是暂停键，
  // 否则是播放键。只放一个三角形的话，播起来还显示「▶」，
  // 会让人以为没点动、想再点一下，其实是暂停。
  const pv = canPlay
    ? '<button class="pv" data-i="' + i + '" title="试听" aria-label="试听这首歌">' +
      '<svg class="ic-play" viewBox="0 0 24 24" width="12" height="12" aria-hidden="true">' +
      '<path d="M8.5 5.6l10 6.4-10 6.4z" fill="currentColor"/></svg>' +
      '<svg class="ic-pause" viewBox="0 0 24 24" width="12" height="12" aria-hidden="true">' +
      '<rect x="7.6" y="5.4" width="2.7" height="13.2" rx="1.1" fill="currentColor"/>' +
      '<rect x="13.7" y="5.4" width="2.7" height="13.2" rx="1.1" fill="currentColor"/></svg>' +
      "</button>"
    : "";
  return '<div class="msong' + (on ? " on" : "") + '" data-i="' + i + '">' +
    '<input type="checkbox" class="mpick" data-i="' + i + '"' +
    (on ? " checked" : "") + ' aria-label="勾选这首歌">' + cov +
    '<div class="meta"><div class="t">' + esc(s.title || "未知曲目") + "</div>" +
    '<div class="a">' + src + sub +
    (s.vip ? '<span class="mtag vip" title="这首歌要会员，没会员下不了">会员</span>' : "") +
    "</div></div>" +
    '<span class="mst"></span>' +
    '<span class="d">' + (s.duration ? fmtDur(s.duration) : "") + "</span>" + pv +
    '<button class="dl" data-i="' + i + '" title="下载" aria-label="下载这首歌">' +
    '<svg viewBox="0 0 24 24" width="13" height="13" aria-hidden="true">' +
    '<path d="M12 3v11m0 0l-4.2-4.2M12 14l4.2-4.2M5 19h14" fill="none" stroke="currentColor"' +
    ' stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>' +
    "</button></div>";
}

function syncMusicSel() {
  const total = mItems.length;
  const n = mSel.size;
  const bar = $("#mBar");
  // 计数条只跟着结果走：没结果就不显示，别留一句「共 N 条」配上空列表。
  // 电影卡没有勾选框，批量条用不上。
  if (bar) bar.hidden = !total || mMode === "movie";
  const all = $("#mAll");
  if (all) {
    all.checked = n > 0 && n === total;
    all.indeterminate = n > 0 && n < total;
  }
  const cnt = $("#mCount");
  const unit = isAggMode() ? "条" : "首";
  if (cnt) cnt.textContent = n ? `已选 ${n} / ${total} ${unit}` : `共 ${total} ${unit}`;
  const b = $("#mBatch");
  if (b) {
    b.disabled = n === 0;
    b.textContent = n ? `下载所选（${n}）` : "下载所选";
  }
  // 列表超出高度才在底部做渐隐，否则最后一行会显得发虚
  const box = $("#mResults");
  if (box) box.classList.toggle("scrollable", box.scrollHeight > box.clientHeight + 2);
}

// 混排（全部档同时搜了音乐和视频）时，给每一段起一行小标题：
// 用户一眼能看出上面是歌、下面是视频，而不是一锅粥。
function groupRow(s, prev) {
  if (lastMode !== "mixed" || !s._g) return "";
  if (prev && prev._g === s._g) return "";
  const name = s._g === "music" ? "音乐" : s._g === "video" ? "视频" : "结果";
  return '<div class="mgroup">' + esc(name) + "</div>";
}

/* ---------- 搜名字时顺手找博主主页 ---------- */
function renderMCreators() {
  const box = $("#mCreators");
  if (!box) return;
  if (!mCreators.length) {
    box.hidden = true;
    box.innerHTML = "";
    return;
  }
  box.innerHTML = '<div class="mchead">要找的可能是博主主页 · 点进去看 TA 的全部作品</div>' +
    mCreators.map(cCreatorRowHTML).join("");
  box.hidden = false;
  box.querySelectorAll(".ccard").forEach((el) => {
    el.onclick = () => {
      const c = mCreators[+el.dataset.i];
      if (!c) return;
      cCreator = c;                // 先把头像 / 名字 / 粉丝数带上，切过去马上就有头部
      openCreatorHome(c.url);
    };
  });
}

/* 只有「全部」「视频」这类会搜到人的档位才顺手找博主；歌 / 音效 / 电影 / 书不凑热闹。
   名字对不上的一律不要：用户搜索很宽松，别搜首歌也弹一排不相干的账号。 */
async function fetchMCreators(q, mode) {
  if ((mMode !== "all" && mMode !== "video") || (mode !== "mixed" && mode !== "video")) return;
  const my = ++mCreatorSeq;
  let r;
  try { r = await post("/api/creator/resolve", { q, limit: 4, name_hint: "" }); }
  catch (e) { return; }
  if (my !== mCreatorSeq) return;
  const ql = q.toLowerCase().replace(/\s+/g, "");
  const list = (r && r.ok && r.mode === "creators") ? (r.creators || []) : [];
  const hit = list.filter((c) => {
    const n = String(c.name || "").toLowerCase().replace(/\s+/g, "");
    const d = String(c.desc || "").toLowerCase().replace(/\s+/g, "");
    return (n && (n.includes(ql) || (n.length >= 2 && ql.includes(n)))) || (ql && d.includes(ql));
  });
  mCreators = hit.slice(0, 4);
  renderMCreators();
}

function renderMusic() {
  // 电影有自己的卡片，别让迟到的聚合结果把它盖成「视频列表」
  if (mMode === "movie") return;
  const box = $("#mResults");
  if (!mItems.length) {
    box.innerHTML = '<div class="mempty">' + (mEmptyText || (lastMode === "sfx"
      ? SFX_EMPTY
      : "没搜到，换个关键词试试")) + "</div>";
    syncMusicSel();
    return;
  }
  box.innerHTML = mItems.map((s, i) => groupRow(s, mItems[i - 1]) + musicRow(s, i)).join("");
  box.scrollTop = 0;                 // 换一批结果要从头看，别继承上次的滚动位置
  box.querySelectorAll(".dl").forEach((b) => {
    b.onclick = () => addMusic([mItems[+b.dataset.i]], b);
  });
  box.querySelectorAll(".pv").forEach((b) => {
    b.onclick = () => previewSong(mItems[+b.dataset.i], b);
  });
  box.querySelectorAll(".mpick").forEach((cb) => {
    cb.onchange = () => {
      const i = +cb.dataset.i;
      if (cb.checked) mSel.add(i); else mSel.delete(i);
      cb.closest(".msong").classList.toggle("on", cb.checked);
      syncMusicSel();
    };
  });
  syncMusicSel();
  syncMusicRows(lastTasks);   // 重画之后把下载状态贴回去
  syncPvButtons();
}

/* ---------- 行内下载状态：让人一眼看出「这首下好没有」 ---------- */
function syncMusicRows(tasks) {
  const box = $("#mResults");
  if (!box || !mItems.length) return;
  const byId = new Map();
  for (const t of tasks || []) byId.set(String(t.id), t);

  box.querySelectorAll(".msong").forEach((el) => {
    const s = mItems[+el.dataset.i];
    if (!s) return;
    const key = mkey(s);
    let rec = mTask.get(key);
    if (rec && rec.tid) {
      const t = byId.get(String(rec.tid));
      if (t) rec.t = t;                 // 记住最后一次看到的快照
    }
    let t = rec ? rec.t : null;
    if (!t) {
      // 还没关联过，就按链接在当前任务里找一遍
      // （从「粘贴链接」加进来的歌，也能在这儿对上）
      const u = musicUrlOf(s);
      if (u) {
        const hit = (tasks || []).find((x) => x.url === u);
        if (hit) {
          rec = { tid: hit.id, t: hit };
          mTask.set(key, rec);
          t = hit;
        }
      }
    }
    const badge = el.querySelector(".mst");
    if (!badge) return;

    let text = "", kind = "";
    if (t) {
      if (t.status === "done") {
        text = "已完成"; kind = "ok";
      } else if (t.status === "error") {
        text = t.err_title || "下载失败"; kind = "err";
      } else if (t.status === "canceled") {
        text = "已取消"; kind = "dim";
      } else if (t.status === "running") {
        text = "下载中 " + Math.floor(t.percent || 0) + "%"; kind = "run";
      } else {
        text = "排队中"; kind = "dim";
      }
    } else {
      const note = mNote.get(key);
      if (note) { text = note.text; kind = note.kind; }
    }

    if (text.length > 9) {
      badge.title = text;
      text = text.slice(0, 9) + "…";
    } else {
      badge.title = text;
    }
    if (badge.textContent !== text) badge.textContent = text;
    badge.className = "mst" + (kind ? " " + kind : "");
    badge.hidden = !text;
    // 下好了就能点开所在文件夹，不用再翻到底下任务区
    badge.classList.toggle("act", kind === "ok");
    badge.onclick = kind === "ok"
      ? () => post("/api/open", { id: rec.tid }).then((r) => {
        if (!r.ok) toast(r.error || "文件还没下载好");
      })
      : null;
  });
}

/* ================= 试听：不用先下载就能听 ================= */

let pvKey = "";        // 正在试听的那首歌（platform|id）
let pvSeq = 0;         // 解析请求的序号：点的快时只认最后那一次，别让迟到的结果把歌换回去
let pvBad = new Set(); // 这一轮里取不到地址的歌（比如 QQ 音乐没登录），自动续播时跳过
let pvRetry = 0;       // 这一首已经断流重取过几次地址（0 = 还没试过）

/* 播放器上用 3:45 这种写法，比「3分45秒」省地方 */
function mmss(sec) {
  sec = Math.max(0, Math.floor(sec || 0));
  const m = Math.floor(sec / 60);
  const r = sec % 60;
  return m + ":" + (r < 10 ? "0" : "") + r;
}

function previewSong(s, btn, auto) {
  if (!s) return;
  const au = $("#auPlayer");
  if (!au) return;
  const key = mkey(s);
  // 用户自己点歌＝新一轮，之前「这首播不了」的记录就不再作数
  if (!auto) pvBad.clear();

  // 点同一首 = 暂停 / 继续
  if (pvKey === key && au.getAttribute("src")) {
    if (au.paused) au.play().catch(() => toast("这条播不出来，换一首试试"));
    else au.pause();
    syncPvButtons();
    return;
  }

  btn.classList.add("busy");
  btn.disabled = true;
  // 音效这类直链不用问服务端要地址，直接丢给 <audio>，点下去就出声
  if (s.kind === "audio" && /^https?:\/\//.test(s.download || "")) {
    pvKey = key;
    pvRetry = 0;
    au.src = s.download;
    au.play().catch(() => toast("这条播不出来，换一条试试"));
    showPlayer(s);
    btn.classList.remove("busy");
    btn.disabled = false;
    syncPvButtons();
    return;
  }
  const my = ++pvSeq;
  post("/api/music/preview", {
    platform: s.platform, id: s.id, title: s.title, artist: s.artist,
  }).then((r) => {
    if (my !== pvSeq) return;          // 期间点了别的歌 / 按了关闭，这条作废
    if (!r.ok) {
      if (auto) {
        // 自动续播：这首拿不到地址就记下来，悄悄往后换一首，
        // 全都换不动了才把条收起来。别为了一首 QQ 音乐把整条播放器关掉
        pvBad.add(key);
        const t = $("#pbTitle");
        if (t) t.textContent = "正在找下一首…";
        if (!playAdjacent(1, true)) stopPreview(true);
      } else {
        toast(r.error || "这首暂时试听不了", 4200);
      }
      return;
    }
    pvKey = key;
    pvRetry = 0;
    au.src = r.url;
    au.play().catch(() => toast("这条播不出来，换一首试试"));
    showPlayer(s);
  }).catch(() => {
    if (my === pvSeq) toast("连接失败，服务可能已经关了");
  }).finally(() => {
    btn.classList.remove("busy");
    btn.disabled = false;
    syncPvButtons();
  });
}

/* 断流后按原进度重取一次地址：拉回来就接着唱，不退回 0:00。
   拉不回来也别在这儿把话说完 —— audio 再报一次 error，那边会收尾。 */
function resumePreview(s, at) {
  const au = $("#auPlayer");
  if (!au || mkey(s) !== pvKey) return;
  post("/api/music/preview", {
    platform: s.platform, id: s.id, title: s.title, artist: s.artist,
  }).then((r) => {
    if (!r.ok) throw new Error(r.error || "no url");
    if (mkey(s) !== pvKey) return;          // 期间点了别的歌，别抢回来
    const seek = () => {
      au.removeEventListener("loadedmetadata", seek);
      if (at > 0.4) { try { au.currentTime = at; } catch (e) {} }
      au.play().catch(() => {});
    };
    au.addEventListener("loadedmetadata", seek);
    au.src = r.url;
    au.play().catch(() => {});
  }).catch(() => {
    if (mkey(s) !== pvKey) return;
    toast("这条音频拉不下来，换一首试试", 3600);
    stopPreview();
  });
}

function showPlayer(s) {
  const bar = $("#pBar");
  if (!bar) return;
  clearTimeout(pvHideTimer);
  bar.classList.remove("out");     // 淡出到一半又点了一首：拉回来继续显示
  bar.hidden = false;
  document.body.classList.add("playing");
  const t = $("#pbTitle");
  if (t) t.textContent = (s.title || "未知曲目") + (s.artist ? " · " + s.artist : "");
  updatePvTime();
  // 听歌的时候手不动，但人明明在。播着就一直报「在用」，
  // 免得更新的看门线程把人当成走了，听着听着软件被重启。
  if (pvBeat) clearInterval(pvBeat);
  reportTouch();
  pvBeat = setInterval(reportTouch, 30000);
}

let pvHideTimer = null;   // 淡出还没走完就又要播下一首，得把这个定时器撤掉
let pvBeat = null;        // 播放期间的心跳（见 showPlayer）

function stopPreview(fade) {
  pvSeq++;               // 让还在路上的解析结果作废，别关完又自己弹回来
  const au = $("#auPlayer");
  if (au) {
    au.pause();
    au.removeAttribute("src");
    try { au.load(); } catch (e) {}
  }
  pvKey = "";
  if (pvBeat) { clearInterval(pvBeat); pvBeat = null; }   // 不播了就别再报「在用」
  const bar = $("#pBar");
  clearTimeout(pvHideTimer);
  // 播完自动收的时候走淡出：条子慢慢沉下去再真的隐藏，
  // 免得歌一停、框子凭空消失。手动点 ✕ 还是立刻关，不给等待感。
  if (bar && fade && !bar.hidden) {
    bar.classList.add("out");
    pvHideTimer = setTimeout(() => {
      if (!bar.classList.contains("out")) return;   // 期间又开播了
      bar.hidden = true;
      bar.classList.remove("out");
      document.body.classList.remove("playing");
    }, 680);          // .35s 站定 + .3s 淡出，跟 CSS 里的 transition-delay 对上
  } else if (bar) {
    bar.hidden = true;
    bar.classList.remove("out");
    document.body.classList.remove("playing");
  }
  syncPvButtons();
}

function updatePvTime() {
  const au = $("#auPlayer");
  if (!au) return;
  const dur = (isFinite(au.duration) && au.duration > 0) ? au.duration : 0;
  const fill = $("#pbBar i");
  if (fill) fill.style.width = (dur ? (au.currentTime / dur * 100) : 0) + "%";
  const tm = $("#pbTime");
  if (tm) tm.textContent = mmss(au.currentTime) + (dur ? " / " + mmss(dur) : "");
}

function syncPvButtons() {
  const au = $("#auPlayer");
  const playing = !!pvKey && !!au && !au.paused && !au.ended;
  const box = $("#mResults");
  if (box) {
    box.querySelectorAll(".msong").forEach((el) => {
      const s = mItems[+el.dataset.i];
      const b = el.querySelector(".pv");
      if (!b || !s) return;
      // on：这行就是当前这首（绿底标住）；playing：它正在响（图标换成暂停）
      const cur = pvKey === mkey(s);
      b.classList.toggle("on", cur);
      b.classList.toggle("playing", cur && playing);
      const lbl = cur && playing ? "暂停" : "试听";
      b.title = lbl;
      b.setAttribute("aria-label", lbl + "这首歌");
    });
  }
  const bar = $("#pBar");
  if (au && bar) bar.classList.toggle("playing", playing);
}

/* 上一首 / 下一首：只挑能试听的歌，电影、没结果的条目直接跳过。
   走到列表一头就到头，不绕回去循环 —— 一绕就永远停不下来，
   用户点上一首/下一首也分不清到底在第几首。 */
function playAdjacent(step, auto) {
  const n = mItems.length;
  if (!n) return false;
  let i = mItems.findIndex((s) => mkey(s) === pvKey);
  if (i < 0) i = step > 0 ? -1 : n;
  for (let k = 1; k <= n; k++) {
    const j = i + step * k;
    if (j < 0 || j >= n) break;
    const s = mItems[j];
    if (!s || !MUSIC_PLATS.includes(s.platform) || pvBad.has(mkey(s))) continue;
    const el = document.querySelector(`#mResults .msong[data-i="${j}"] .pv`);
    previewSong(s, el || document.createElement("span"), auto);
    return true;
  }
  return false;
}

function initPreview() {
  const au = $("#auPlayer");
  if (!au) return;
  au.addEventListener("timeupdate", updatePvTime);
  au.addEventListener("loadedmetadata", updatePvTime);
  au.addEventListener("play", syncPvButtons);
  au.addEventListener("pause", syncPvButtons);
  au.addEventListener("ended", () => {
    au.currentTime = 0;
    // 一首放完就收工：条子淡出、音频归位。
    // 不再自动接下一首——用户要的是「放完自己走开」，
    // 想接着听就在列表里点，或者用 ⏭。
    stopPreview(true);
  });
  au.addEventListener("error", () => {
    if (!au.getAttribute("src")) return;      // 主动 stopPreview 也会触发 error
    // 断流不一定是这条不能放：网络抖一下、源站换节点、代理断一下，
    // <audio> 都会直接报错。以前一律当场把播放器收掉，用户看到的就是
    // 「刚还好好的，点一下别处歌就没了」。先按当前进度重取一次地址，
    // 真拉不回来才认输。
    const cur = mItems.find((s) => mkey(s) === pvKey);
    if (cur && MUSIC_PLATS.indexOf(cur.platform || "") >= 0 && pvRetry < 1) {
      pvRetry++;
      resumePreview(cur, au.currentTime || 0);
      return;
    }
    toast("这条音频拉不下来，换一首试试", 3600);
    stopPreview();
  });

  const play = $("#pbPlay");
  if (play) play.onclick = () => {
    if (!pvKey) return;
    if (au.paused) au.play().catch(() => toast("这条播不出来，换一首试试"));
    else au.pause();
  };
  const stop = $("#pbStop");
  if (stop) stop.onclick = () => stopPreview();   // 别把 event 当 fade 传进去
  // 上一首 / 下一首也走「自动续播」那套：碰上取不到地址的（QQ 音乐没登录之类）
  // 就安静跳过，别停在一首永远放不出来的歌上
  const prev = $("#pbPrev");
  if (prev) prev.onclick = () => playAdjacent(-1, true);
  const next = $("#pbNext");
  if (next) next.onclick = () => playAdjacent(1, true);
  const pbar = $("#pbBar");
  if (pbar) pbar.onclick = (e) => {
    if (!isFinite(au.duration) || au.duration <= 0) return;
    const r = pbar.getBoundingClientRect();
    const x = (e.clientX - r.left) / r.width;
    au.currentTime = Math.max(0, Math.min(1, x)) * au.duration;
    updatePvTime();
  };
}

/* ================= 听歌识曲 ================= */

// 不知道歌名的时候用：录一段（或丢个视频进来），让 Shazam 认。
// 认出来直接当搜索词去搜，省掉自己敲歌名。
const REC_SECONDS = 10;      // 录多久。10 秒足够认，再长只是白等
const REC_MAX_MB = 20;       // 上传上限，跟后端对齐

let recStream = null;        // 麦克风流 / 电脑声音流
let recMr = null;            // MediaRecorder
let recChunks = [];
let recTimer = null;
let recLeft = 0;
let recBusy = false;         // 正在识别，别让人连点
let recAbort = false;        // 半路取消：录下的那段别拿去识别

// 从哪儿录：mic = 麦克风对着外放，sys = 直接抓电脑里正在放的声音。
// 记住上回的选择：常录电脑声音的人不用每次再点一下。
function recSavedSource() {
  try {
    return localStorage.getItem("vdl.rec.src") === "sys" ? "sys" : "mic";
  } catch (e) {
    return "mic";
  }
}
let recSource = recSavedSource();

function recListenTip() {
  return (recSource === "sys" ? "正在听电脑的声音… " : "正在听… ") + recLeft + " 秒";
}

function recOpen(on) {
  const bar = $("#recBar");
  if (!bar) return;
  bar.hidden = !on;
  const btn = $("#mRec");
  if (btn) btn.classList.toggle("on", on);
  if (on) {
    recIdle();
  } else {
    recCleanup();
  }
}

// 平时：提示 + 两个入口
function recIdle() {
  document.querySelectorAll("#recSrc .rs").forEach((b) =>
    b.classList.toggle("on", b.dataset.r === recSource));
  recSetButtons({ act: "录一段", pick: true, x: "取消" });
  recSetTip(recSource === "sys"
    ? "录电脑里正在放的声音：点「录一段」，在弹窗里选「整个屏幕」，把「分享音频」勾上"
    : "对着手机或音箱录一段，也可以选个视频/音频文件", "");
}

// 换录哪儿的来源；录着的时候不让换，免得半路换源录出半截
function recPickSource(v) {
  if (recStream) return;
  recSource = v === "sys" ? "sys" : "mic";
  try { localStorage.setItem("vdl.rec.src", recSource); } catch (e) {}
  document.querySelectorAll("#recSrc .rs").forEach((b) =>
    b.classList.toggle("on", b.dataset.r === recSource));
  recIdle();
}

function recSetTip(text, kind) {
  const t = $("#recTip");
  if (t) t.textContent = text;
  const d = $("#recDot");
  if (d) d.className = "rcdot" + (kind ? " " + kind : "");
}

function recSetButtons(o) {
  const act = $("#recAct"), pick = $("#recPick"), x = $("#recX");
  if (act) {
    act.hidden = !o.act;
    if (o.act) act.textContent = o.act;
  }
  if (pick) pick.hidden = !o.pick;
  if (x) {
    x.hidden = !o.x;
    if (o.x) x.textContent = o.x;
  }
  // 录着的时候锁住来源，但别把它藏起来（藏了布局会跳）
  recLockSource(!!recStream);
}

function recLockSource(locked) {
  const src = $("#recSrc");
  if (!src) return;
  src.classList.toggle("busy", locked);
  src.querySelectorAll("button").forEach((b) => { b.disabled = locked; });
}

function recCleanup() {
  if (recTimer) { clearInterval(recTimer); recTimer = null; }
  recAbort = true;                 // 收工了，正在录的那段别再去识别
  try { if (recMr && recMr.state !== "inactive") recMr.stop(); } catch (e) {}
  if (recStream) {
    recStream.getTracks().forEach((t) => t.stop());
    recStream = null;
  }
  recMr = null;
  recChunks = [];
  recBusy = false;
  recLockSource(false);        // 收工了把来源解锁，别让它一直灰着
}

async function recStart() {
  if (recStream) { recStop(); return; }        // 再点一下就是停
  if (!navigator.mediaDevices || !window.MediaRecorder) {
    recSetTip("这个浏览器录不了音，用「选文件」吧", "err");
    return;
  }
  const stream = await recOpenStream();
  if (!stream) { recIdle2(); return; }          // 失败原因已经在 recOpenStream 里说了
  recStream = stream;
  recChunks = [];
  recAbort = false;
  const canOpus = window.MediaRecorder.isTypeSupported
    && MediaRecorder.isTypeSupported("audio/webm;codecs=opus");
  try {
    recMr = new MediaRecorder(recStream, canOpus ? { mimeType: "audio/webm;codecs=opus" } : undefined);
  } catch (e) {
    recSetTip("录音没起来，用「选文件」吧", "err");
    recCleanup();
    return;
  }
  recMr.ondataavailable = (e) => { if (e.data && e.data.size) recChunks.push(e.data); };
  recMr.onstop = () => {
    if (recAbort) { recAbort = false; return; }
    const blob = new Blob(recChunks, { type: (recMr && recMr.mimeType) || "audio/webm" });
    recReleaseMic();
    if (blob.size < 2048) {
      recSetTip("这段太短了，没录到声音。再来一次", "err");
      recIdle2();
      return;
    }
    recUpload(blob, "webm");
  };
  recMr.start();
  recLeft = REC_SECONDS;
  recSetButtons({ act: "停止", pick: false, x: "取消" });
  recSetTip(recListenTip(), "rec");
  recTimer = setInterval(() => {
    recLeft -= 1;
    if (recLeft <= 0) { recStop(); return; }
    recSetTip(recListenTip(), "rec");
  }, 1000);
}

// 按来源取流：麦克风直接要；电脑声音得先让用户选共享哪一个窗口/屏幕。
// 系统内录在浏览器里只有这一条路（getDisplayMedia 的音频轨道），
// Windows 上选「整个屏幕」并勾「分享音频」就能录到全系统声音。
async function recOpenStream() {
  if (recSource !== "sys") {
    try {
      return await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (e) {
      recSetTip("没拿到麦克风。点地址栏左边的图标允许一下，或者换「系统声音」/「选文件」", "err");
      return null;
    }
  }
  if (!navigator.mediaDevices.getDisplayMedia) {
    recSetTip("这个浏览器录不了电脑的声音，换「麦克风」或「选文件」", "err");
    return null;
  }
  let cap = null;
  try {
    // 必须连视频一起要：Chrome 的分享选择器只有在带了画面时才弹，
    // 拿到手立刻把画面轨道扔掉，只留声音。
    cap = await navigator.mediaDevices.getDisplayMedia({
      video: true,
      audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false },
    });
  } catch (e) {
    // 用户自己关掉选择器不算出错，别拿红字吓人：回到「可以再来一次」
    if (e && e.name === "NotAllowedError") { recIdle(); return null; }
    recSetTip("没能开始录电脑的声音，再点一次试试", "err");
    return null;
  }
  const audios = cap.getAudioTracks();
  cap.getVideoTracks().forEach((t) => { t.stop(); cap.removeTrack(t); });
  if (!audios.length) {
    cap.getTracks().forEach((t) => t.stop());
    recSetTip("刚才选的那个没带声音。再点一次，选「整个屏幕」并勾上「分享音频」；"
      + "Mac 上只能连标签页的声音，要选正在放歌的那个标签页", "err");
    return null;
  }
  // 用户在分享条上按「停止共享」时，也跟着把录音收尾
  audios[0].onended = () => {
    if (recMr && recMr.state !== "inactive") recStop();
  };
  return new MediaStream(audios);
}

function recStop() {
  if (recTimer) { clearInterval(recTimer); recTimer = null; }
  if (recMr && recMr.state !== "inactive") recMr.stop();
}

function recReleaseMic() {
  if (recStream) {
    recStream.getTracks().forEach((t) => t.stop());
    recStream = null;
  }
}

// 出错后回到「可以再来一次」
function recIdle2() {
  recSetButtons({ act: "录一段", pick: true, x: "取消" });
}

function b64Of(buf) {
  // 分块转，一次性 apply 会爆栈
  const u8 = new Uint8Array(buf);
  let s = "";
  const CH = 0x8000;
  for (let i = 0; i < u8.length; i += CH) {
    s += String.fromCharCode.apply(null, u8.subarray(i, i + CH));
  }
  return btoa(s);
}

async function recUpload(blob, ext) {
  if (recBusy) return;
  recBusy = true;
  recSetButtons({ act: "", pick: false, x: "取消" });
  recSetTip("在找这首歌…", "rec");
  try {
    const b64 = b64Of(await blob.arrayBuffer());
    const r = await post("/api/music/recognize", { data: b64, ext });
    if (!r.ok) {
      recSetTip(r.error || "没认出来，再来一次", "err");
      recIdle2();
      return;
    }
    recOpen(false);
    // 认出来了：搜索框填上，直接搜。
    // 先切回音乐来源 —— 视频页的搜索用的是另一套接口，歌名丢进去没意义
    if (mMode !== "music") {
      mMode = "music";
      localStorage.setItem("mMode2", mMode);
      syncModeUI();          // 模式按钮、平台行、来源行一次摆好
    }
    $("#mQuery").value = r.query || ((r.title || "") + " " + (r.artist || "")).trim();
    resetResults();
    const who = [r.title, r.artist].filter(Boolean).join(" · ");
    await musicSearch($("#mQuery").value);
    // 搜索过程会把提示刷成「搜索中…」，搜完再把「听出来了」补回去 ——
    // 不然后面看这屏的人不知道这些结果是听出来的
    $("#mHint").textContent = mItems.length
      ? "听出来了：" + who
      : "听出来了「" + who + "」，但国内几个平台都没搜到（多半是版权）";
  } catch (e) {
    recSetTip("识别失败了，再试一次", "err");
    recIdle2();
  } finally {
    recBusy = false;
  }
}

function recPickFile() {
  const inp = $("#recFile");
  if (inp) inp.click();
}

function initRecognize() {
  const btn = $("#mRec");
  if (!btn) return;
  btn.onclick = () => {
    const bar = $("#recBar");
    recOpen(!bar || bar.hidden);
  };
  const act = $("#recAct");
  if (act) act.onclick = () => { recStart(); };
  document.querySelectorAll("#recSrc .rs").forEach((b) => {
    b.onclick = () => recPickSource(b.dataset.r);
  });
  const pick = $("#recPick");
  if (pick) pick.onclick = recPickFile;
  const x = $("#recX");
  if (x) x.onclick = () => recOpen(false);
  const file = $("#recFile");
  if (file) {
    file.onchange = () => {
      const f = file.files && file.files[0];
      file.value = "";                       // 同一个文件再选一次也要能触发
      if (!f) return;
      if (f.size > REC_MAX_MB * 1024 * 1024) {
        recSetTip("文件太大了（超过 " + REC_MAX_MB + "MB）。截一小段，或者直接录音",
          "err");
        return;
      }
      const ext = (f.name.split(".").pop() || "").toLowerCase();
      recUpload(f, ext || "mp3");
    };
  }
}

/* ================= 电影条目卡 ================= */

/* 封面 / 海报的地址。
   B站图床浏览器直连会被 Chrome 的 ORB 拦掉（net::ERR_BLOCKED_BY_ORB），
   豆瓣图床有防盗链 —— 这两类统一走服务端代取，
   服务端还会顺手把 B站原图压成小图（原图一张 1.8MB，列表里扛不住）。 */
const IMG_PROXY_HOST = /(^|\.)(hdslb|doubanio|bilibili|ytimg|ggpht|googleusercontent)\.com/i;
function imgUrl(u) {
  if (!u) return "";
  // 网易云封面原图动辄几百 KB，列表里缩一下够看就行
  if (/music\.126\.net/.test(u) && u.indexOf("param=") < 0) u += "?param=200y200";
  // YouTube 缩略图统一收成 mqdefault 小图（hq720 / maxres 太大，有的规格还 404）
  if (/ytimg\.com/.test(u) && /\/vi\/[^/]+\//.test(u)) {
    u = u.replace(/\/vi\/([^/]+)\/[^/?#]+.*$/, "/vi/$1/mqdefault.jpg");
  }
  if (IMG_PROXY_HOST.test(u)) return "/api/proxy_img?u=" + encodeURIComponent(u);
  return u;
}

function movieCard(m, i) {
  const cov = m.cover
    ? '<span class="poster"><img src="' + esc(imgUrl(m.cover)) + '" alt="" loading="lazy"'
      + ' onerror="this.remove()"></span>'
    : "";
  const rate = m.rating
    ? '<span class="mrate">' + esc(String(m.rating)) + " 分</span>"
    : "";
  const bits = [];
  if (m.year) bits.push(esc(m.year));
  if (m.genres && m.genres.length) bits.push(esc(m.genres.join(" / ")));
  if (m.duration) bits.push(esc(m.duration));
  if (m.region) bits.push(esc(m.region));
  const crew = [];
  if (m.director) crew.push("导演 " + esc(m.director));
  if (m.actors) crew.push("主演 " + esc(m.actors));

  const b = m.bili;
  let tags = "";
  if (b) {
    tags += '<span class="mtag" data-k="ok">B站有正版 · ' + esc(b.kind || "") + "</span>";
    if (b.vip) tags += '<span class="mtag" data-k="vip">大会员</span>';
    if (b.ep_size) tags += '<span class="mtag">' + esc(String(b.ep_size)) + " 集</span>";
    if (b.score) tags += '<span class="mtag">站内 ' + esc(String(b.score)) + " 分</span>";
  } else {
    tags += '<span class="mtag">B站暂无正版</span>';
  }

  let acts = "";
  if (b && b.dl_url) {
    acts += '<button class="mbtn primary" data-act="dl" data-i="' + i + '">下载正片</button>';
  }
  if (b && b.ep_size) {
    acts += '<button class="mbtn" data-act="eps" data-i="' + i + '">选集</button>';
  }
  if (b && b.url) {
    acts += '<button class="mbtn" data-act="open" data-i="' + i + '">在B站看</button>';
  }
  acts += '<button class="mbtn" data-act="mat" data-i="' + i + '">找解说素材</button>';
  if (m.url) acts += '<button class="mbtn" data-act="db" data-i="' + i + '">豆瓣详情</button>';

  return '<div class="mmovie">' + cov +
    '<div class="mbody"><div class="mtop"><span class="mt">' + esc(m.title || "未命名") + "</span>" +
    '<span class="my">' + (m.year ? esc(m.year) : "") + "</span>" + rate + "</div>" +
    (bits.length ? '<div class="mmeta">' + bits.join(" · ") + "</div>" : "") +
    (crew.length ? '<div class="mmeta">' + crew.join(" · ") + "</div>" : "") +
    (m.summary ? '<div class="mline">' + esc(m.summary) + "</div>" : "") +
    '<div class="mactions">' + tags + acts + "</div>" +
    "</div></div>";
}

function renderMovies() {
  const box = $("#mResults");
  if (!mItems.length) {
    box.innerHTML = '<div class="mempty">没搜到这部片子，换个简称试试</div>';
    return;
  }
  box.innerHTML = mItems.map(movieCard).join("");
  box.scrollTop = 0;
  box.querySelectorAll(".mbtn").forEach((b) => {
    b.onclick = () => movieAction(b.dataset.act, +b.dataset.i, b);
  });
}

async function movieAction(act, i, btn) {
  const m = mItems[i];
  if (!m) return;
  if (act === "open") {
    if (m.bili && m.bili.url) window.open(m.bili.url, "_blank", "noopener");
    return;
  }
  if (act === "db") {
    if (m.url) window.open(m.url, "_blank", "noopener");
    return;
  }
  if (act === "mat") {
    // 跳到视频搜索，找这部片的解说/花絮/混剪
    const t = (m.title || "").split(" ")[0];
    mMode = "video";
    localStorage.setItem("mMode2", mMode);
    syncModeUI();
    $("#mBar").hidden = true;
    $("#mQuery").value = t + " 解说";
    musicSearch(t + " 解说");
    return;
  }
  if (act === "dl") {
    const u = m.bili && (m.bili.dl_url || m.bili.url);
    if (!u) return;
    const old = btn ? btn.textContent : "";
    if (btn) { btn.disabled = true; btn.textContent = "…"; }
    // 带上片名：番剧页 yt-dlp 只给「正片」，用我们查到的真名
    await submitBlocks([{ text: u, title: m.title || "" }]);
    if (btn) {
      btn.disabled = false;
      btn.textContent = "已加入";
      setTimeout(() => { btn.textContent = old; }, 1600);
    }
    return;
  }
  if (act === "eps") {
    if (!m.bili || !m.bili.url) return;
    const old = btn ? btn.textContent : "";
    if (btn) { btn.disabled = true; btn.textContent = "…"; }
    try {
      const r = await post("/api/movie/episodes", { url: m.bili.url, limit: 40 });
      if (!r.ok || !(r.items || []).length) {
        toast(r.error || "没取到集数，正片页可以直接下");
        return;
      }
      showEpisodes(m, r.items);
    } catch (e) {
      toast("取集数失败，稍后再试");
    } finally {
      if (btn) { btn.disabled = false; btn.textContent = old; }
    }
  }
}

/* 选集弹层：列出每一集，点一下就加进任务 */
function showEpisodes(m, eps) {
  const old = $("#mEps");
  if (old) old.remove();
  const box = document.createElement("div");
  box.id = "mEps";
  box.className = "meps";
  box.innerHTML = '<div class="meps-box"><div class="meps-hd"><b>' + esc(m.title || "") + "</b>" +
    '<button class="meps-x" title="关闭">×</button></div>' +
    '<div class="meps-list">' + eps.map((e, i) =>
      '<div class="mep"><span class="mep-n">' + esc(e.index || (i + 1)) + "</span>" +
      '<span class="mep-t">' + esc(e.title || "") + "</span>" +
      '<button class="mep-dl" data-u="' + esc(e.url) + '" data-t="' +
      esc((m.title || "") + " " + (e.index || "") + " " + (e.title || "")) + '">下</button></div>'
    ).join("") + "</div>" +
    '<div class="meps-ft"><button class="mep-all">全下（' + eps.length + " 集）</button></div></div>";
  document.body.appendChild(box);
  box.querySelector(".meps-x").onclick = () => box.remove();
  box.querySelectorAll(".mep-dl").forEach((b) => {
    b.onclick = async () => {
      b.disabled = true;
      b.textContent = "…";
      await submitBlocks([{ text: b.dataset.u, title: b.dataset.t }]);
      b.disabled = false;
      b.textContent = "已加";
    };
  });
  const all = box.querySelector(".mep-all");
  if (all) {
    all.onclick = async () => {
      all.disabled = true;
      all.textContent = "加入中…";
      await submitBlocks(eps.map((e, i) => ({
        text: e.url,
        title: (m.title || "") + " " + (e.index || "") + " " + (e.title || "")
      })));
      all.textContent = "已加入 " + eps.length + " 集";
      setTimeout(() => { all.disabled = false; }, 1500);
    };
  }
}

async function movieSearch(q) {
  q = (q || $("#mQuery").value || "").trim();
  if (!q) { $("#mQuery").focus(); return; }
  resetResults();
  const round = searchRound;
  $("#mHint").textContent = `电影搜索「${q}」…`;
  $("#mGo").disabled = true;
  try {
    const r = await post("/api/movie/search", { q, limit: 10 });
    if (round !== searchRound) return;
    if (!r.ok) { $("#mHint").textContent = r.error || "搜索失败"; return; }
    mItems = r.items || [];
    renderMovies();
    const errs = (r.errors || []).join("；");
    $("#mHint").textContent = mItems.length ? errs : (errs || "没搜到，换个片名或简称试试");
  } catch (e) {
    if (round === searchRound) $("#mHint").textContent = "没连上，稍等一下再搜一次";
  } finally {
    if (round === searchRound) $("#mGo").disabled = false;
  }
}

// 按类型挑源：音效只要音效源，电子书只要书源，视频只要视频源。
// needZh：关键词是中文时，把「只认英文关键词」的素材站（Mixkit）剔掉——
// 中文进去会被机翻成单个单词，回来一堆八竿子打不着的素材。
// 拿不到清单就交给后端按默认来（返回 null），别塞个空数组把搜索堵死。
function sourceIdsFor(kind, needZh) {
  const want = kind === "sfx" ? "audio" : kind === "book" ? "book" : "video";
  const ids = (vSources || []).filter((x) => (x.kind || "video") === want)
    .filter((x) => !needZh || x.zh !== false)
    .map((x) => x.id);
  if (ids.length) return ids;
  if (kind === "sfx") return ["mixkit_sfx", "freesound"];
  return needZh ? ["bili", "youtube"] : null;
}

// 只挑了一个来源、又一条都没出来时，说清是「这个源没连上 / 没这条书」，
// 别让用户以为是自己关键词写错了（点了 YouTube 却看到「换个关键词」很离谱）。
// 电子书、音效这类模式虽然 vPlat 还是 all，但实际只会搜一家（见 sourceIdsFor），
// 这时同样要把后端给的原因显示出来——否则唯一的书源没连上，用户只看到
// 「没搜到，换个关键词试试」，以为自己搜错了。
function singleSourceProblem(r) {
  if (!isAggMode() || (r.items || []).length) return "";
  const srcs = r.sources || [];
  const onlyOne = vPlat !== "all" ? [vPlat] : sourceIdsFor(lastMode);
  const sid = onlyOne.length === 1 ? onlyOne[0] : "";
  if (!sid) return "";
  const s = srcs.find((x) => x.id === sid);
  if (!s || (s.state !== "fail" && s.state !== "skip")) return "";
  const name = s.name || sourceName(sid);
  if (sid === "youtube") {
    return `${name} 连不上。这个站在境外，先在电脑上开梯子（VPN）再搜`;
  }
  // 后端已经给了人话（比如「Open Library 没找到符合条件的《…》」、
  // 「对方嫌问得太勤，先歇一会儿」），直接端给用户，比统一的一句强得多
  if (s.msg) return s.msg;
  return `${name} 这会儿没回应，过一会儿再试一次`;
}

// 「全部」：先问后端这关键词是什么，再决定搜音乐 / 音效 / 视频 / 书 / 电影。
// 看不出类型（没有任何提示词）就音乐和视频一起搜，不再一律按视频兜底——
// 「告白气球」被判成视频、只搜出 B站 + YouTube，是这类误判里最扎眼的一个。
async function resolveMode(q) {
  if (mMode !== "all") return { mode: mMode, auto: null };
  try {
    const g = await post("/api/search/intent", { q });
    if (g && g.ok && g.kind) {
      if (g.weak) return { mode: "mixed", auto: g };
      if (g.kind !== "all" && MODES.indexOf(g.kind) >= 0) {
        return { mode: g.kind, auto: g };
      }
    }
  } catch (e) { /* 识别失败别把搜索卡住，两类都搜 */ }
  return { mode: "mixed", auto: null };
}

// 「全部」搜出结果后只摆该摆的那一排：
// 认出来是音乐就把音乐平台换上来；其余情况第二排一律不出现——
// 「全部」就是全类型全来源，结果里每条都带着来源标签，不需要再让用户挑一遍站。
function applyResultUI(mode) {
  if (mMode !== "all" || vPlat !== "all") return;
  const bar = $("#mVPlats");
  const plats = $("#mPlats");
  const music = mode === "music";
  if (bar) { bar.hidden = true; bar.innerHTML = ""; }
  if (plats) plats.hidden = !music;
}

async function musicSearch(q) {
  q = (q || $("#mQuery").value || "").trim();
  if (!q) { $("#mQuery").focus(); return; }
  // 搜索框里来的是链接（手打的、回车提交的都算）：别当关键词搜，按链接路由
  const us = urlsIn(q);
  if (us.length) {
    const mq = $("#mQuery");
    if (mq && mq.value.trim() === q) mq.value = "";
    await routeLinkText(q, us);
    return;
  }
  rememberSearch(q);        // 重启 / 更新后靠它把这一屏摆回来
  const round0 = searchRound;
  // 识别的时候用户可能已经换了类型或又搜了一次 —— 这一轮直接作废
  const resolved = await resolveMode(q);
  if (round0 !== searchRound) return;
  const mode = resolved.mode;
  const autoKind = resolved.auto;
  lastMode = mode;
  if (mode === "movie") return movieSearch(q);

  resetResults();
  searchCacheKey = searchKeyOf(q);     // 这屏结果归到这个 key 下，慢源补完也写回它
  if (mode === "mixed") { fetchMCreators(q, "mixed"); return mixedSearch(q); }
  if (mode === "video") fetchMCreators(q, "video");
  const round = searchRound;
  const agg = mode !== "music";
  const where = mode === "sfx" ? ""
    : agg ? (vPlat === "all" ? "所有来源" : sourceName(vPlat))
      : (PLAT_NAME[mPlat] || "全网");
  $("#mHint").textContent = autoKind
    ? `识别为${autoKind.label} · 正在搜「${q}」…`
    : (where ? `${where} 搜索「${q}」…` : `正在找「${q}」的音效…`);
  if (agg) vLastQuery = q;
  $("#mGo").disabled = true;
  try {
    const ids = vPlat !== "all" ? [vPlat] : sourceIdsFor(mode);
    const r = agg
      ? await post("/api/search", {
          q, limit: 24, kind: mode,
          // 「全部」交给后端统一识别 + 清洗关键词 + 选源；
          // 手动点了某个来源就只搜那一个，不再自作主张
          auto: mMode === "all" && vPlat === "all",
          sources: ids,
          book_filter: mode === "book" ? { ...bookFilter } : undefined,
        })
      : await post("/api/music/search", { platform: mPlat, q, limit: 24 });
    if (round !== searchRound) return;
    if (!r.ok) { $("#mHint").textContent = r.error || "搜索失败"; return; }
    mItems = r.items || [];
    mEmptyText = singleSourceProblem(r);
    renderMusic();
    applyResultUI(mode);
    // 各来源搜到几条、谁没连上，单独一行说清楚
    if (agg) { renderSourceHint(r); scheduleMore(r); }
    const errs = (r.errors || []).join("；");
    const tag = autoKind ? `识别为${autoKind.label} · ` : "";
    if (mode === "sfx") {
      // 音效只说"找到几条"：不报站名，也不让用户去挑站
      $("#mHint").textContent = mItems.length
        ? tag + `找到 ${mItems.length} 条` + ((r.pending || []).length ? "，还在补…" : "")
        : tag + SFX_EMPTY;
    } else {
      const bad = singleSourceProblem(r);
      $("#mHint").textContent = mItems.length
        ? tag + (errs || `找到 ${mItems.length} 条`)
        : (bad || errs || (autoKind
            ? `识别为${autoKind.label}，没搜到，换个说法试试`
            : "没搜到，换个关键词或换个来源"));
    }
    cachePut(searchCacheKey);      // 切回这一档时直接摆这屏
  } catch (e) {
    if (round === searchRound) $("#mHint").textContent = "没连上，稍等一下再搜一次";
  } finally {
    if (round === searchRound) $("#mGo").disabled = false;
  }
}

// 「全部」+ 关键词看不出类型（没有「音效 / 素材 / 电影」这类提示词）：
// 音乐和视频一起搜，音乐排前面。两边都有结果时列表分两段，各带一行小标题。
// 一个链接只能是一种东西，但一个关键词不是 —— 搜「告白气球」既可能是歌，
// 也可能是翻唱视频，全给出来让用户挑，比替他猜错强。
async function mixedSearch(q) {
  const round = searchRound;
  $("#mHint").textContent = `音乐和视频一起搜「${q}」…`;
  $("#mGo").disabled = true;
  const soft = (p) => p.catch(() => null);
  // 音乐那边要连两个平台，偶尔会慢。别让它拖着视频一起等，
  // 十几秒还没回来就先用手上的结果，另一段照常给。
  const capped = (p, ms) => Promise.race([
    soft(p), new Promise((r) => setTimeout(() => r(null), ms)),
  ]);
  try {
    const [m, v] = await Promise.all([
      // 「全部」档没有平台可选，就按全网搜
      capped(post("/api/music/search", { platform: "all", q, limit: 12 }), 15000),
      capped(post("/api/search", {
        q, limit: 30, kind: "video", auto: false, sources: sourceIdsFor("video", true),
      }), 15000),
    ]);
    if (round !== searchRound) return;
    const songs = (m && m.ok && Array.isArray(m.items)) ? m.items : [];
    const vids = (v && v.ok && Array.isArray(v.items)) ? v.items : [];
    mItems = songs.map((x) => Object.assign({}, x, { _g: "music" }))
      .concat(vids.map((x) => Object.assign({}, x, { _g: "video" })));
    mEmptyText = "";
    renderMusic();
    applyResultUI("mixed");
    if (!mItems.length) {
      const why = [!m && "音乐没连上", !v && "视频没连上"].filter(Boolean).join("，");
      $("#mHint").textContent = why || "没搜到，换个关键词或换个来源";
      return;
    }
    const parts = [];
    if (songs.length) parts.push(songs.length + " 首歌");
    if (vids.length) parts.push(vids.length + " 条视频");
    let hint = parts.join(" · ");
    // 某一段空着必须说清楚：是没连上，还是真的没有。
    // 只说「12 首歌」，用户会以为软件把视频给漏了。
    if (!vids.length) {
      const srcs = (v && v.sources) || [];
      const down = srcs.filter((s) => s.state === "fail");
      if (!v) hint += "（视频还没回来）";
      else if (srcs.length && down.length === srcs.length) {
        hint += "（" + down.map((s) => s.name).join("、") + " 没连上）";
      } else hint += "（视频没搜到）";
    }
    if (!songs.length) hint += "（音乐没搜到）";
    $("#mHint").textContent = hint;
    cachePut(searchCacheKey);
  } catch (e) {
    if (round === searchRound) $("#mHint").textContent = "没连上，稍等一下再搜一次";
  } finally {
    if (round === searchRound) $("#mGo").disabled = false;
  }
}

/* ---------- 会员曲：找一份能直接下的替代源 ---------- */
// 网易云没会员时，搜到 VIP 歌点下载必然失败。这里先问一句「别处有没有
// 能直接下的」，有就摆一个「下这首」的按钮，点一下换源，而不是把人钉在
// 「去开会员」上。返回 true 表示已经处理过（别再加任务了）。
function altHint(html) {
  const el = $("#mHint");
  if (!el) return;
  el.innerHTML = html || "";
}

async function vipAltFlow(song, btn) {
  const old = btn ? btn.textContent : "";
  if (btn) { btn.disabled = true; btn.textContent = "…"; }
  altHint("这首要会员，正在别处找能直接下的…");
  let r = null;
  try {
    r = await post("/api/music/alt", {
      platform: song.platform, id: song.id,
      title: song.title || "", artist: song.artist || "",
    });
  } catch (e) {
    r = null;
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = old; }
  }
  if (!r || !r.ok || !r.hit) {
    altHint(esc("这首只有会员能下，别处也没找到能直接下的")
      + (song.platform === "netease" ? " · 在「设置 → 账号」贴一个会员 cookie 就能下" : ""));
    return true;
  }
  if (r.same) return false;            // 其实能下（会员还有效），走正常流程
  const hit = r.hit;
  const plat = PLAT_NAME[hit.platform] || hit.platform;
  const why = hit.same_platform
    ? "网易云另有免费版本"
    : plat + "上有能直接下的";
  altHint("这首要会员 · " + esc(why) + "：" + "<b>" + esc(hit.title || "")
    + (hit.artist ? " · " + esc(hit.artist) : "") + "</b>"
    + '<button class="altgo" type="button">下这首</button>');
  const b = $("#mHint .altgo");
  if (b) {
    b.onclick = () => {
      altHint("");
      addMusic([Object.assign({}, hit, { _alt: true })], null);
    };
  }
  return true;
}

async function addMusic(list, btn, presetDir) {
  if (!list.length) return;
  // 混排时一次点击里可能既有歌又有视频：各走各的管线，
  // 别把视频链接当成歌丢给音乐接口（反过来也一样）
  const songs = list.filter((x) => MUSIC_PLATS.indexOf(x.platform || "") >= 0 && x.kind !== "video");
  const rest = list.filter((x) => songs.indexOf(x) < 0);
  // 单首会员曲：先找替代源再决定加不加，别塞一条注定失败的任务进列表。
  // 批量选的歌不拦，逐首去问会卡很久，让它们在任务里各自报错更实在。
  if (songs.length === 1 && songs[0].vip && !songs[0]._alt) {
    if (await vipAltFlow(songs[0], btn)) return;
  }
  let taskDir = typeof presetDir === "string" ? presetDir : "";
  if (!presetDir && cfg && cfg.out_dir_ask) {
    taskDir = await openPicker(null, "");
    if (!taskDir) { toast("没选位置，这次先不下", 3200); return; }
  }
  if (songs.length && rest.length) {
    try {
      await addMusic(songs, null, taskDir);
      await addMusic(rest, null, taskDir);
    } finally {
      syncMusicSel();        // 按钮文案按当前选中数量重算
    }
    return;
  }
  // 音效：直链进队列，但标题得用搜到的名字，
  // 否则文件名会变成 assets_mixkit_co_2393 这种一串网址
  const isSfx = list.every((x) => x.kind === "audio" &&
    MUSIC_PLATS.indexOf(x.platform || "") < 0);
  if (isSfx) {
    const oldv = btn ? btn.textContent : "";
    if (btn) { btn.disabled = true; btn.textContent = "…"; }
    try {
      const r = await post("/api/sfx/add", {
        out_dir: taskDir,
        items: list.map((x) => ({
          url: x.download || x.url, title: x.title || "", author: x.author || "",
          platform: x.platform || "", id: x.id || "",
        })),
      });
      if (!r.ok) { toast(r.error || "没加进去"); return; }
      // 记下「哪条音效对应哪个任务」，行里才能显示进度和「已下好」
      (r.pairs || []).forEach((p) => {
        if (!p.song) return;
        mTask.set(p.platform + "|" + p.song, { tid: String(p.tid) });
        mNote.delete(p.platform + "|" + p.song);
      });
      (r.skipped || []).forEach((s) => {
        if (!s.song) return;
        const key = s.platform + "|" + s.song;
        if (s.tid) {
          mTask.set(key, { tid: String(s.tid),
            t: { id: String(s.tid), status: s.status || "", percent: s.status === "done" ? 100 : 0 } });
        } else {
          mNote.set(key, { text: "以前下过", kind: "dim" });
        }
      });
      const skipped = r.skipped || [];
      let msg = r.count ? "已加入 " + r.count + " 条" : "";
      if (skipped.length) {
        const done = skipped.filter((s) => s.status === "done").length;
        msg += (msg ? "，" : "") + (done === skipped.length
          ? done + " 条早就下好了"
          : skipped.length + " 条没加：" + (skipped[0].reason || "已经在列表里了"));
      }
      toast(msg || "没有可添加的", skipped.length ? 4200 : 2400);
      if (taskFilter !== "all") setFilter("all");
    } catch (e) {
      toast("连接失败，服务可能已经关了");
    } finally {
      if (btn) { btn.disabled = false; btn.textContent = oldv; }
    }
    return;
  }
  // 视频 / 电子书结果：把链接丢回普通下载管线，跟贴链接一个待遇。
  // 只认 rest（音乐以外的），否则音乐条目一旦带了 kind 就会被当成直链素材。
  if (rest.length && rest.every((x) => x.kind === "video" || x.kind === "audio" || x.kind === "book")) {
    const old = btn ? btn.textContent : "";
    if (btn) { btn.disabled = true; btn.textContent = "…"; }
    try {
      // 素材站给的是可直接下的 mp4 / mp3 直链，B站那些才是页面链接。
      // 电子书顺手把书名和封面带上：任务卡不用等解析就知道是哪本，
      // 也不会只剩一个地球图标。
      await submitBlocks(rest.map((x) => (x.kind === "book"
        ? { text: x.download || x.url, title: x.title || "", thumb: x.cover || "" }
        : { text: x.download || x.url })));
    } finally {
      if (btn) { btn.disabled = false; btn.textContent = old; }
    }
    return;
  }
  const old = btn ? btn.textContent : "";
  if (btn) { btn.disabled = true; btn.textContent = "…"; }
  try {
    const r = await post("/api/music/add", { items: list, out_dir: taskDir });
    if (r.ok) {
      // 记下「哪首歌对应哪个任务」，搜索结果行里才能直接显示进度和结果
      (r.pairs || []).forEach((p) => {
        const key = p.platform + "|" + p.song;
        const rec = mTask.get(key) || {};
        rec.tid = p.tid;
        mTask.set(key, rec);
        mNote.delete(key);
      });
      const skipped = r.skipped || [];
      skipped.forEach((s) => {
        const key = s.platform + "|" + s.song;
        if (s.tid) {
          // 已经有这条任务了：跟着那条任务走，状态交给轮询填
          const st = s.status || "";
          mTask.set(key, {
            tid: String(s.tid),
            t: st ? { id: String(s.tid), status: st, percent: st === "done" ? 100 : 0 } : null,
          });
          mNote.delete(key);
        } else {
          // 以前下过、文件还在历史里
          mNote.set(key, { text: "以前下过", kind: "dim" });
        }
      });

      let msg = r.count ? "已加入 " + r.count + " 首" : "";
      if (skipped.length) {
        const done = skipped.filter((s) => s.status === "done").length;
        if (done === skipped.length) {
          msg += (msg ? "，" : "") + done + " 首早就下好了";
        } else {
          msg += (msg ? "，" : "") + skipped.length + " 首没加："
            + (skipped[0].reason || "已经在列表里了");
          if (skipped.length > 1) msg += " 等";
        }
      }
      toast(msg || "没有可添加的", skipped.length ? 4200 : 2400);
      if (taskFilter !== "all") setFilter("all");   // 否则音乐标签下看不到新任务
    } else {
      toast(r.error || "加入失败");
    }
    poll();
  } catch (e) {
    toast("连接失败");
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = old; }
  }
}

if ($("#mGo")) $("#mGo").onclick = () => musicSearch();
if ($("#mQuery")) {
  $("#mQuery").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); musicSearch(); }
  });
  // 搜索框被清空了，上一个关键词的结果就该跟着收起来，
  // 不然会留着一屏旧结果看着像没反应
  $("#mQuery").addEventListener("input", (e) => {
    if (e.isComposing) return;
    if ($("#mQuery").value.trim()) return;
    resetResults();
    $("#mHint").textContent = SOURCE_GUIDE[mMode] || "";
  });
}

if ($("#mAll")) {
  $("#mAll").onchange = () => {
    if ($("#mAll").checked) mItems.forEach((_, i) => mSel.add(i));
    else mSel.clear();
    renderMusic();
  };
}

if ($("#mBatch")) {
  $("#mBatch").onclick = async () => {
    const list = [...mSel].sort((a, b) => a - b).map((i) => mItems[i]).filter(Boolean);
    if (!list.length) return;
    await addMusic(list, $("#mBatch"));
    mSel.clear();
    renderMusic();
  };
}

/* ================= 历史 ================= */
let histItems = [];
let historyRequest = 0;
const historyDate = new Intl.DateTimeFormat("zh-CN", { dateStyle: "medium", timeStyle: "short" });

function histRow(x, i) {
  // 跟搜索结果一样用 span 装着 img，图没出来时占位还在
  const cov = '<span class="cov" data-p="' + esc(x.platform || "") + '">'
    + (x.thumb ? '<img src="' + esc(imgUrl(x.thumb)) + '" alt="" loading="lazy"'
      + ' onerror="this.remove()">' : "")
    + "</span>";
  const done = new Date(Number(x.done_at) * 1000);
  const sub = [x.platform_name || "", x.author || "", x.size ? fmtSize(x.size) : "",
    x.done_at && Number.isFinite(done.getTime()) ? historyDate.format(done) : "",
    x.failed_count ? `部分完成 · ${x.failed_count} 个失败` : ""]
    .filter(Boolean).join(" · ");
  const title = esc(x.title || x.url || "未命名");
  const meta = cov + '<span class="hmeta"><span class="ht" title="' + title + '">' + title + '</span>' +
    '<span class="hs">' + esc(sub) + '</span></span>';
  if (!x.path) return '<div class="hitem">' + meta + '</div>';
  return '<button type="button" class="hitem hlocate" data-i="' + i + '">' + meta +
    '<span class="hlocate-label">定位</span></button>';
}

let histTotal = 0;

function renderHistory(q) {
  const box = $("#histList");
  const foot = $("#histFoot");
  // 历史一条都没有时，导出 / 清空都没意义：空态只留搜索框和一句空话
  if (foot) foot.hidden = histTotal === 0;
  if (!histItems.length) {
    box.innerHTML = `<div class="mempty">${q ? "没有匹配的下载记录" : "还没有下载记录"}</div>`;
    return;
  }
  box.innerHTML = histItems.map(histRow).join("");
  box.querySelectorAll(".hlocate").forEach((el) => {
    const x = histItems[+el.dataset.i];
    el.onclick = async () => {
      try {
        const r = await post("/api/open", { path: x.path });
        if (!r.ok) toast(r.error || "文件已经不在了");
      } catch (e) {
        toast("没能定位文件，检查下载器是否还在运行");
      }
    };
  });
}

async function loadHistory(q) {
  const id = ++historyRequest;
  try {
    const r = await fetch("/api/history?q=" + encodeURIComponent(q || ""));
    if (!r.ok) throw new Error("history request failed");
    const data = await r.json();
    if (id !== historyRequest) return;
    histItems = data.items || [];
    if (!q) histTotal = histItems.length;
    const clr = $("#clearHist");
    if (clr && clr.dataset.armed !== "1") clr.textContent = "清空下载历史…";
    renderHistory(q);
  } catch (e) {
    if (id === historyRequest) $("#histList").innerHTML = '<div class="mempty">读不到历史，稍后再试</div>';
  }
}

function openHist() {
  showDrawer("#histDrawer", "#closeHist");
  // 先拿一次不带关键词的总数，用来决定底部「导出 / 清空」摆不摆
  fetch("/api/history?q=").then((x) => x.json()).then((d) => {
    histTotal = (d.items || []).length;
    renderHistory($("#histQ").value.trim());
  }).catch(() => {});
  loadHistory($("#histQ").value.trim());
}

if ($("#openHist")) $("#openHist").onclick = openHist;
if ($("#closeHist")) $("#closeHist").onclick = closeAllDrawers;
if ($("#histQ")) {
  let ht = 0;
  $("#histQ").addEventListener("input", () => {
    ++historyRequest;
    clearTimeout(ht);
    ht = setTimeout(() => loadHistory($("#histQ").value.trim()), 220);
  });
}

if ($("#exportCsv")) {
  $("#exportCsv").onclick = async () => {
    const r = await fetch("/api/export").then((x) => x.json());
    if (r.ok) toast("已导出 " + r.count + " 条到下载位置", 3200);
    else toast(r.error || "导出失败");
  };
}

if ($("#clearHist")) {
  $("#clearHist").onclick = () => {
    const btn = $("#clearHist");
    armedClick(btn, "再点一次确认清空", async () => {
      btn.textContent = "清空下载历史…";
      await post("/api/history_clear", {});
      histTotal = 0;
      loadHistory($("#histQ").value.trim());
      toast("已清空下载历史，已下好的文件都还在");
    }, () => { btn.textContent = "清空下载历史…"; });
  };
}

/* ================= 合集 / 主页：搜创作者、列作品、勾选批量下载 ================= */
let cMode = "";            // "creators" | "collections" | "videos" | ""
let cKind = "works";       // works | likes | collections | music
let cItems = [];
let cCreators = [];
let cCollections = [];
let cCollection = null;    // 正在看的某个合集（里面是作品列表）
let cHomeQuery = "";       // 这个号的主页地址：切换「作品 / 喜欢 / 合集 / 音乐」时回到它
let cSel = new Set();
let cCreator = null;
let cCursor = "";
let cHasMore = false;
let cTotal = 0;
let cOrder = "pubdate";
let cKeyword = "";
let cQueryText = "";
let cSeq = 0;              // 请求序号：点得快时只认最后一次，别让迟到的结果盖回去
let cLoading = false;

/* 各家能看哪些内容：抖音有原声，B站只有合集没有原声；别的平台只有作品 */
const CREATOR_KINDS = {
  douyin: [["works", "作品"], ["likes", "喜欢"], ["collections", "合集"], ["music", "音乐"]],
  bilibili: [["works", "作品"], ["likes", "喜欢"], ["collections", "合集"]],
};

function creatorKinds() {
  const p = (cCreator && cCreator.platform) || "";
  return CREATOR_KINDS[p] || [];
}

function cTypesHTML() {
  const kinds = creatorKinds();
  if (!kinds.length) return "";
  let h = '<div class="ctypes" id="cTypes">';
  kinds.forEach(([k, label]) => {
    h += '<button type="button" class="ctype' + (cKind === k ? " on" : "") +
      '" data-k="' + k + '">' + label + '</button>';
  });
  h += '</div>';
  if (cMode === "videos" && cKind === "collections" && cCollection) {
    h += '<button type="button" class="cback" id="cColBack">← 返回合集列表</button>';
  }
  return h;
}

function cColHTML(col, i) {
  const sub = [col.count ? col.count + " 条作品" : "", col.desc || ""].filter(Boolean).join(" · ");
  return '<div class="ccard ccol" data-i="' + i + '" title="打开这个合集，查看并下载里面的作品">' +
    (col.cover
      ? '<img class="ccov" src="' + esc(creatorImg(col.cover)) + '" alt="" loading="lazy">'
      : '<span class="ccov"></span>') +
    '<div class="cinfo"><div class="cname">' + esc(col.name || "合集") + '</div>' +
    '<div class="csub">' + esc(sub || "合集") + '</div></div>' +
    '<button type="button" class="cgo">查看作品</button>' +
    '</div>';
}

function bindCreatorChrome() {
  document.querySelectorAll("#cTypes .ctype").forEach((b) => {
    b.onclick = () => {
      if (cLoading) return;
      const k = b.dataset.k || "works";
      if (k === cKind && !cCollection) return;
      creatorSwitchKind(k);
    };
  });
  const back = $("#cColBack");
  if (back) back.onclick = () => { if (!cLoading) creatorSwitchKind("collections"); };
  const da = $("#cDlAll");
  if (da) da.onclick = () => creatorDownloadAll(da);
}

function creatorSwitchKind(k) {
  const home = cHomeQuery || (cCreator && cCreator.url) || (/^https?:\/\//i.test(cQueryText) ? cQueryText : "");
  if (!home) return;
  cKind = k || "works";
  cCollection = null;
  const q = $("#cQuery");
  if (q && /^https?:\/\//i.test(home)) q.value = home;
  creatorResolve(home, "", false, true, (cCreator && cCreator.name) || "", cKind);
}

function fmtFans(n) {
  n = +n || 0;
  if (n >= 10000) return (n / 10000).toFixed(n >= 100000 ? 0 : 1) + " 万";
  return String(n);
}

function creatorImg(u) {
  return u ? imgUrl(u) : "";
}

function cHeadHTML(showDl) {
  const c = cCreator || {};
  const isCols = cMode === "collections";
  const sub = [c.platform_name || "B站",
               c.fans ? fmtFans(c.fans) + " 粉丝" : ""];
  if (isCols) {
    const n = cTotal || cCollections.length;
    if (n) sub.push("共 " + n + " 个合集");
  } else if (cKind === "collections" && cCollection) {
    sub.push((cCollection.name || "合集") + " · 合集");
  } else if (cKind === "likes") {
    sub.push("公开的喜欢");
  } else if (cKind === "music") {
    sub.push("用过的原声");
  } else if (cTotal) {
    sub.push("共 " + cTotal + " 条");
  }
  const dlLabel = cKind === "likes" ? "下载全部喜欢"
    : cKind === "music" ? "下载全部原声" : "下载全部作品";
  const dlTitle = cKind === "likes" ? "自动展开剩余页面，并把 TA 公开的喜欢全部加入下载"
    : cKind === "music" ? "自动展开剩余页面，并把用过的原声全部加入下载"
    : "自动展开剩余页面，并把 TA 的全部作品加入下载";
  return '<div class="chead">' +
    (c.avatar
      ? '<img class="cav" src="' + esc(creatorImg(c.avatar)) + '" alt="">'
      : '<span class="cav"></span>') +
    '<div class="cinfo"><div class="cname">' + esc(c.name || "作品列表") + '</div>' +
    '<div class="csub">' + esc(sub.filter(Boolean).join(" · ")) + '</div></div>' +
    '<div class="cacts">' +
    (showDl && cMode === "videos"
      ? '<button type="button" class="call" id="cDlAll" title="' + esc(dlTitle) + '">' + dlLabel + '</button>'
      : '') +
    (c.url ? '<a class="copen" href="' + esc(c.url) + '" target="_blank" rel="noopener">' + esc(c.link_label || "主页 ↗") + '</a>' : '') +
    '</div></div>';
}

function cCreatorRowHTML(c, i) {
  const sub = [c.platform_name || "", c.fans ? fmtFans(c.fans) + " 粉丝" : "",
               c.desc || ""].filter(Boolean).join(" · ");
  return '<div class="ccard" data-i="' + i + '" title="进入主页，查看并下载全部作品">' +
    (c.avatar
      ? '<img class="cav" src="' + esc(creatorImg(c.avatar)) + '" alt="">'
      : '<span class="cav"></span>') +
    '<div class="cinfo"><div class="cname">' + esc(c.name || "") + '</div>' +
    '<div class="csub">' + esc(sub) + '</div></div>' +
    '<button type="button" class="cgo">进入主页</button>' +
    '</div>';
}

function cVideoRowHTML(it, i) {
  const on = cSel.has(i);
  const cover = it.cover || it.thumb
    ? '<img src="' + esc(creatorImg(it.cover || it.thumb)) + '" alt="" loading="lazy">'
    : "";
  const who = (it.author && cCreator && it.author === cCreator.name) ? "" : it.author;
  const meta = [who || "", it.date || ""].filter(Boolean).join(" · ");
  return '<div class="msong' + (on ? " on" : "") + '">' +
    '<input type="checkbox" class="mpick" data-i="' + i + '"' + (on ? " checked" : "") +
    ' aria-label="选择这条作品">' +
    '<div class="cov w" data-p="' + esc(it.platform || "") + '">' + cover + '</div>' +
    '<div class="meta"><div class="t"><a href="' + esc(it.url) +
    '" target="_blank" rel="noopener" title="' + esc(it.title || "") + '">' +
    esc(it.title || it.url) + '</a></div>' +
    '<div class="a">' + esc(meta || (cCreator && cCreator.name) || "") + '</div></div>' +
    (it.duration ? '<span class="d">' + esc(fmtDur(it.duration)) + '</span>' : "") +
    '</div>';
}

function syncCreatorSel() {
  const total = cItems.length, n = cSel.size;
  const all = $("#cAll");
  if (all) {
    all.checked = n > 0 && n === total;
    all.indeterminate = n > 0 && n < total;
  }
  const cnt = $("#cCount");
  if (cnt) cnt.textContent = n ? `已选 ${n} / ${total} 条` : `共 ${total} 条`;
  const b = $("#cBatch");
  if (b) {
    b.disabled = n === 0;
    b.textContent = n ? `下载所选（${n}）` : "下载所选";
  }
  const box = $("#cResults");
  if (box) box.classList.toggle("scrollable", box.scrollHeight > box.clientHeight + 2);
}

function renderCreator() {
  const box = $("#cResults");
  const bar = $("#cBar");
  const chips = $("#cChips");
  if (!box) return;
  if (chips) {
    chips.hidden = cMode !== "videos" || cKind !== "works" || !!cCollection
      || !!(cCreator && cCreator.platform_name === "红果短剧");
  }
  const typesHost = $("#cTypesHost");
  const typesHtml = (cMode === "collections" || cMode === "videos") && cCreator ? cTypesHTML() : "";
  const panel = $("#creatorPanel");
  if (panel) panel.classList.toggle("chome", !!typesHtml);
  if (typesHost) {
    typesHost.innerHTML = typesHtml;
    typesHost.hidden = !typesHtml;
  }
  if (cMode === "creators") {
    if (bar) bar.hidden = true;
    box.innerHTML = cCreators.map(cCreatorRowHTML).join("");
    // 整张卡片都能点：点进去就是 TA 的主页（头像、作品列表、一键下载全部）
    box.querySelectorAll(".ccard").forEach((el) => {
      el.onclick = () => {
        const c = cCreators[+el.dataset.i];
        if (!c) return;
        $("#cQuery").value = c.url;
        cKeyword = "";
        const kw = $("#cKw");
        if (kw) kw.value = "";
        cCreator = c;
        cKind = "works";
        cCollection = null;
        cCollections = [];
        cHomeQuery = c.url;
        creatorResolve(c.url, "", false, false, c.name);
      };
    });
    return;
  }

  if (cMode === "collections") {
    if (bar) bar.hidden = true;
    let html = cHeadHTML(false);
    if (cCollections.length) {
      html += cCollections.map(cColHTML).join("");
      if (cHasMore) {
        html += '<div class="cmore-row">' +
          '<button type="button" class="cmore" id="cMoreCol"' + (cLoading ? " disabled" : "") + '>' +
          (cLoading ? "正在展开…" : "展开更多合集") + '</button></div>';
      }
    } else {
      html += '<div class="mempty">' + esc((cCreator && cCreator.name ? "TA 还没有创建合集" : "没有找到合集")) + '</div>';
    }
    box.innerHTML = html;
    bindCreatorChrome();
    box.querySelectorAll(".ccol").forEach((el) => {
      el.onclick = () => {
        const col = cCollections[+el.dataset.i];
        if (!col) return;
        cCollection = col;
        cKind = "collections";
        cQueryText = col.url;
        const q = $("#cQuery");
        if (q) q.value = col.url;
        creatorResolve(col.url, "", false, false, (cCreator && cCreator.name) || "", "collections");
      };
    });
    const mc = $("#cMoreCol");
    if (mc) mc.onclick = () => {
      if (cLoading) return;
      creatorResolve(cHomeQuery, cCursor, true, false, (cCreator && cCreator.name) || "", "collections");
    };
    return;
  }

  if (!cItems.length) {
    // 上面提示行已经把原因说清楚了，下面就不再重复一句，免得同一件事显示两遍
    const hintNow = $("#cHint");
    const explained = !!(hintNow && hintNow.textContent.trim());
    if (cCreator) {
      if (bar) bar.hidden = true;
      const why = cKind === "likes" ? "对方没公开「喜欢」列表，或者列表是空的"
        : cKind === "music" ? "这条主页的作品里没找到可下载的原声"
        : "这个主页没有可下载的作品";
      box.innerHTML = cHeadHTML(false) +
        (explained ? "" : '<div class="mempty">' + esc(why) + '</div>');
      bindCreatorChrome();
      syncCreatorSel();
      return;
    }
    // 还没搜过：占位符已经说了怎么用，下面不再重复一句灰字
    box.innerHTML = (cQueryText && !explained)
      ? '<div class="mempty">没找到，换个名字，或直接粘贴主页 / 合集链接</div>' : "";
    syncCreatorSel();
    return;
  }
  if (bar) bar.hidden = !cItems.length;
  const more = cHasMore
    ? '<div class="cmore-row">' +
      '<button type="button" class="cmore" id="cMore"' + (cLoading ? " disabled" : "") + '>' +
      (cLoading ? "正在展开…" :
        (cTotal ? "展开更多（已显示 " + cItems.length + " / " + cTotal + "）" : "展开更多")) +
      '</button>' +
      '<button type="button" class="cmore" id="cMoreAll"' + (cLoading ? " disabled" : "") + '>' +
      (cTotal ? "全部展开（共 " + cTotal + " 条）" : "全部展开") +
      '</button></div>'
    : "";
  box.innerHTML = cHeadHTML(true) + cItems.map(cVideoRowHTML).join("") + more;
  box.querySelectorAll(".mpick").forEach((cb) => {
    cb.onchange = () => {
      const i = +cb.dataset.i;
      if (cb.checked) cSel.add(i); else cSel.delete(i);
      cb.closest(".msong").classList.toggle("on", cb.checked);
      syncCreatorSel();
    };
  });
  const mb = $("#cMore");
  if (mb) mb.onclick = () => creatorResolve(cQueryText, cCursor, true, false);
  const ma = $("#cMoreAll");
  if (ma) ma.onclick = () => creatorExpandAll(ma);
  bindCreatorChrome();
  syncCreatorSel();
}

/* 把剩余页全部拉完（不直接动界面），返回 {ok, error}。调用方负责 ++cSeq 和渲染。 */
async function creatorExpandRemaining(onTick) {
  let guard = 0;
  while (cHasMore && cCursor && guard++ < 200 && cItems.length < 3000) {
    if (onTick) onTick(cItems.length);
    // 页大小必须和首次展开一致，否则 B站 按页码翻会漏掉中间的作品
    const r = await post("/api/creator/resolve", {
      q: cQueryText, cursor: cCursor, limit: 30, order: cOrder,
      keyword: cKeyword, refresh: false, kind: cKind,
      name_hint: (cCreator && cCreator.name) || "",
    });
    if (!r.ok) return { ok: false, error: r.error || "展开中断" };
    const known = new Set(cItems.map((x) => x.url));
    let added = 0;
    for (const it of (r.items || [])) {
      if (known.has(it.url)) continue;
      known.add(it.url);
      cItems.push(it);
      cSel.add(cItems.length - 1);
      added++;
    }
    const nextCur = r.next || "";
    cTotal = r.total || cTotal;
    if (!added || !nextCur) {          // 别在一页空结果上死循环
      cHasMore = false;
      cCursor = "";
      break;
    }
    cCursor = nextCur;
    cHasMore = !!r.has_more;
  }
  return { ok: true };
}

/* 一次把剩余页全部拉完（默认全选），点一下就能下整个号的视频 */
async function creatorExpandAll(btn) {
  if (cLoading) return;
  const seq = ++cSeq;
  cLoading = true;
  if (btn) { btn.disabled = true; btn.textContent = "正在展开…"; }
  try {
    const res = await creatorExpandRemaining((n) => {
      if (btn) btn.textContent = "正在展开 " + n + "…";
    });
    if (seq !== cSeq) return;
    cLoading = false;
    renderCreator();
    if (!res.ok) { toast(res.error || "展开中断"); return; }
    toast(`已展开 ${cItems.length} 条` + (cHasMore ? "（到上限，可继续点展开）" : "，全部已选中"));
  } catch (e) {
    if (seq !== cSeq) return;
    cLoading = false;
    renderCreator();
    toast("展开失败：" + (e.message || ""));
  }
}

/* 主页上的「下载全部作品」：先把没展开的页自动翻完，再整号加入下载队列 */
async function creatorDownloadAll(btn) {
  if (cLoading) return;
  if (!cItems.length) return;
  const seq = ++cSeq;
  cLoading = true;
  if (btn) {
    btn.disabled = true;
    btn.textContent = cHasMore ? "正在获取全部作品…" : "正在加入…";
  }
  try {
    if (cHasMore) {
      const res = await creatorExpandRemaining((n) => {
        if (btn) btn.textContent = "正在获取全部作品 " + n + "…";
      });
      if (seq !== cSeq) return;
      if (!res.ok) {
        cLoading = false;
        renderCreator();
        toast(res.error || "获取全部作品失败，可以先下载已展开的部分");
        return;
      }
    }
    cLoading = false;
    if (!cItems.length) { renderCreator(); toast("这个主页没有可取的作品"); return; }
    cSel = new Set(cItems.map((_, i) => i));
    renderCreator();
    const dl = $("#cDlAll");
    if (dl) dl.disabled = true;
    const nb = $("#cBatch");
    if (nb) await creatorDownload(nb);
    if (dl) dl.disabled = false;
  } catch (e) {
    if (seq !== cSeq) return;
    cLoading = false;
    renderCreator();
    toast("加入失败：" + (e.message || ""));
  }
}

async function creatorResolve(q, cursor, append, refresh, nameHint, kind) {
  q = (q || "").trim();
  if (!q) { toast("输入创作者名字或主页链接"); return; }
  const askKind = kind || cKind || "works";
  const seq = ++cSeq;
  cLoading = true;
  const hint = $("#cHint");
  if (hint && !append) hint.textContent = "正在列举…";
  if (append) renderCreator();
  let r;
  try {
    r = await post("/api/creator/resolve", {
      q, cursor: cursor || "", limit: 30, order: cOrder,
      keyword: cKeyword, refresh: !!refresh, name_hint: nameHint || "",
      kind: askKind,
    });
  } catch (e) {
    if (seq !== cSeq) return;
    cLoading = false;
    if (hint) hint.textContent = "连接失败：" + (e.message || "服务没响应");
    renderCreator();
    return;
  }
  if (seq !== cSeq) return;
  cLoading = false;
  cQueryText = q;
  try { localStorage.setItem("cLastQuery", q); } catch (e) {}
  if (!r.ok) {
    if (!append) {
      // 只是切换这个号的「喜欢 / 合集 / 音乐」失败：保留头像和标签，别把整个主页清空
      const sameCreator = cCreator && cHomeQuery && q === cHomeQuery;
      if (sameCreator) {
        cMode = "videos"; cKind = askKind; cItems = []; cSel.clear(); cCollection = null;
      } else {
        cMode = ""; cItems = []; cCreators = []; cSel.clear(); cCreator = null;
        cCollections = []; cCollection = null; cHomeQuery = "";
      }
    }
    if (hint) hint.textContent = r.error || "没列出来";
    // 「要登录 / Cookie 失效」这类：顺手弹一条带「去登录」按钮的提示，别只留一行灰字
    if (!append && loginTargetOf(r.error) !== null) toast(r.error, 6000);
    renderCreator();
    return;
  }
  if (r.mode === "creators") {
    cMode = "creators";
    cCreators = r.creators || [];
    cItems = []; cSel.clear(); cCreator = null;
    cCollections = []; cCollection = null; cHomeQuery = ""; cKind = "works";
    if (hint) hint.textContent = [r.hint,
      r.total ? "搜到 " + r.total + " 个相关账号" : ""].filter(Boolean).join(" · ");
    renderCreator();
    return;
  }
  if (r.mode === "collections") {
    cMode = "collections";
    cKind = "collections";
    cCollection = null;
    cItems = []; cSel.clear();
    cCreator = r.creator || cCreator;
    if (cCreator && cCreator.url) cHomeQuery = cCreator.url;
    cCollections = append ? cCollections.concat(r.collections || []) : (r.collections || []);
    cCursor = r.next || "";
    cHasMore = !!r.has_more;
    cTotal = r.total || cCollections.length;
    if (hint) hint.textContent = r.hint || "点开合集查看里面的作品，可整集勾选或一键下载";
    renderCreator();
    return;
  }
  cMode = "videos";
  cKind = r.kind || askKind || "works";
  cCreator = r.creator || cCreator;
  if (cCreator && cCreator.url) cHomeQuery = cCreator.url;
  if (r.collection) cCollection = r.collection;
  else if (cKind !== "collections") cCollection = null;
  cCursor = r.next || "";
  cHasMore = !!r.has_more;
  cTotal = r.total || 0;
  if (append) {
    const known = new Set(cItems.map((x) => x.url));
    let added = 0;
    for (const it of (r.items || [])) {
      if (known.has(it.url)) continue;
      known.add(it.url);
      cItems.push(it);
      cSel.add(cItems.length - 1);
      added++;
    }
    if (!added) cHasMore = false;
  } else {
    cItems = r.items || [];
    cSel = new Set(cItems.map((_, i) => i));   // 默认全选已展开的，可直接下
  }
  if (hint) {
    const thing = cKind === "likes" ? "喜欢" : cKind === "music" ? "原声" : "作品";
    hint.textContent = r.hint || (!cItems.length ? ""
      : "已勾选已展开的" + thing + "，可取消勾选，也可一键下载全部");
  }
  renderCreator();
}

async function creatorDownload(btn) {
  const list = cItems.filter((_, i) => cSel.has(i));
  if (!list.length) return;
  let taskDir = "";
  if (cfg && cfg.out_dir_ask) {
    taskDir = await openPicker(null, "");
    if (!taskDir) { toast("没选位置，这次先不下", 3200); return; }
  }
  const old = btn.textContent;
  btn.disabled = true;
  btn.textContent = "正在加入…";
  try {
    const r = await post("/api/creator/download", { items: list, out_dir: taskDir });
    const n = r.count || (r.added || []).length;
    const sk = (r.skipped || []).length;
    if (n && sk) toast(`已加入 ${n} 个下载任务，跳过 ${sk} 条（已下过或已在列表里，没重复下）`, 3600);
    else if (n) toast(`已加入 ${n} 个下载任务`);
    else if (sk) toast(`这 ${sk} 条之前下过或已在列表里，没有重复下`, 3600);
    else toast(r.error || "加入失败");
  } catch (e) {
    toast("加入失败：" + (e.message || ""));
  }
  btn.disabled = false;
  btn.textContent = old;
  syncCreatorSel();
}

function openCreatorHome(url) {
  applyTab("creator");
  const q = $("#cQuery");
  if (q) q.value = url;
  cKeyword = "";
  const kw = $("#cKw");
  if (kw) kw.value = "";
  cKind = "works";
  cCollection = null;
  cCollections = [];
  cHomeQuery = "";
  cCreator = null;
  creatorResolve(url, "", false, false);
}

function initCreator() {
  const q = $("#cQuery");
  const go = $("#cGo");
  const kw = $("#cKw");
  if (!q || !go) return;
  const run = (refresh) => {
    cKeyword = kw ? kw.value.trim() : "";
    const qv = q.value.trim();
    if (qv !== cQueryText && qv !== cHomeQuery) {
      cKind = "works";
      cCollection = null;
      cCollections = [];
      cHomeQuery = "";
      cCreator = null;
    }
    creatorResolve(qv, "", false, refresh);
  };
  go.onclick = () => run(false);
  q.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); run(false); }
  });
  /* 粘上就查：链接、整段分享文案（抖音「长按复制…查看TA的更多作品」那种）直接开找，
     不用再点一下「查找」。输入框里只留链接本身，整段话看着乱。 */
  q.addEventListener("paste", (e) => {
    const cd = e.clipboardData || window.clipboardData;
    const text = cd ? cd.getData("text") : "";
    if (!text) return;
    const us = urlsIn(text);
    if (!us.length) return;                // 不是链接：当普通文字粘（搜名字）
    e.preventDefault();
    q.value = text.trim() === us[0] ? text.trim() : us[0];
    cKeyword = kw ? kw.value.trim() : "";
    if (q.value.trim() !== cHomeQuery && q.value.trim() !== cQueryText) {
      cKind = "works";
      cCollection = null;
      cCollections = [];
      cHomeQuery = "";
      cCreator = null;
    }
    creatorResolve(q.value, "", false, false);
  });
  if (kw) {
    kw.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && cMode === "videos" && /^https?:\/\//i.test(cQueryText)) {
        e.preventDefault(); run(false);
      }
    });
  }
  document.querySelectorAll("#cChips .chip").forEach((b) => {
    b.onclick = () => {
      document.querySelectorAll("#cChips .chip").forEach((x) => x.classList.toggle("on", x === b));
      cOrder = b.dataset.o || "pubdate";
      if (cMode === "videos" && /^https?:\/\//i.test(cQueryText)) run(false);
    };
  });
  const all = $("#cAll");
  if (all) {
    all.onchange = () => {
      cSel = all.checked ? new Set(cItems.map((_, i) => i)) : new Set();
      $("#cResults").querySelectorAll(".mpick").forEach((cb) => {
        const on = cSel.has(+cb.dataset.i);
        cb.checked = on;
        cb.closest(".msong").classList.toggle("on", on);
      });
      syncCreatorSel();
    };
  }
  const inv = $("#cInvert");
  if (inv) {
    inv.onclick = () => {
      const next = new Set();
      cItems.forEach((_, i) => { if (!cSel.has(i)) next.add(i); });
      cSel = next;
      $("#cResults").querySelectorAll(".mpick").forEach((cb) => {
        const on = cSel.has(+cb.dataset.i);
        cb.checked = on;
        cb.closest(".msong").classList.toggle("on", on);
      });
      syncCreatorSel();
    };
  }
  const batch = $("#cBatch");
  if (batch) batch.onclick = () => creatorDownload(batch);

  /* 记住上次查的是谁，重开软件点进「合集 / 主页」能接着展开 */
  const last = localStorage.getItem("cLastQuery") || "";
  if (last && !q.value) q.value = last;
  renderCreator();
}

/* Esc：在高级页先退回常用页，再按一次才关 —— 和浏览器后退一个习惯 */
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  const adv = $("#setAdv");
  const setOn = $("#drawer") && $("#drawer").classList.contains("on");
  if (setOn && adv && !adv.hidden) { setPane(false); return; }
  closeAllDrawers();
});

applyTab(tabMode, true);
initPreview();
initRecognize();
initCreator();
applyExtBanner();           // 有上次缓存就首帧摆好横幅，稍后轮询再校正，不把页面顶下去
loadLogins(true);          // 首屏就要知道自己有没有装小助手（首页横幅 / 设置红点）
if (tabMode === "creator" && $("#cQuery").value.trim()) {
  creatorResolve($("#cQuery").value, "", false, false);
}

/* 先量一下这台的显卡跟不跟得上。
   全屏动画在软件渲染上（驱动被降级、GPU 进程崩过一次、远程桌面、核显太老）
   一帧要六七十毫秒，弹窗那点位移+缩放会掉成幻灯片，看着就是「点了半天才出来」。
   两条路认定：一是 WebGL 直接暴露了 SwiftShader / 软件光栅化，二是量十六帧中位数
   超过 30ms（不到 33fps）。认了就只做淡入，一帧到位。只影响观感，不动功能。 */
function detectSlowRender() {
  const mark = () => document.documentElement.classList.add("slow-render");
  try {
    const c = document.createElement("canvas");
    const gl = c.getContext("webgl") || c.getContext("experimental-webgl");
    const dbg = gl && gl.getExtension("WEBGL_debug_renderer_info");
    const r = dbg ? String(gl.getParameter(dbg.UNMASKED_RENDERER_WEBGL) || "") : "";
    if (/swiftshader|software|llvmpipe|basic render/i.test(r)) { mark(); return; }
  } catch (e) { /* 没 WebGL 就当硬件正常，下面还有一道 */ }

  requestAnimationFrame(function once() {
    let last = 0, n = 0;
    const samples = [];
    const step = (now) => {
      if (last && n > 3) samples.push(now - last);   // 头几帧是启动尾巴，不算
      last = now;
      if (++n < 20) return requestAnimationFrame(step);
      if (!samples.length) return;
      samples.sort((a, b) => a - b);
      if (samples[Math.floor(samples.length / 2)] > 30) mark();
    };
    requestAnimationFrame(step);
  });
}
setTimeout(detectSlowRender, 2400);

// 先把「境外站通不通」探好（结果在后端缓存 60 秒），贴链接时就能立刻提醒。
// 必须把 body 读掉，不然这条请求一直挂着不结束，页面永远到不了「加载完」
setTimeout(() => {
  fetch("/api/net").then((r) => r.json()).catch(() => {});
}, 800);
// 第一次进搜索页，先给句引导，别让人对着空白框发呆
if (tabMode === "music") {
  const h = $("#mHint");
  if (h && !h.textContent) h.textContent = SOURCE_GUIDE[mMode] || "";
  // 上次搜过的词摆回来（更新重启后尤其重要：用户回来还是那一屏）
  restoreSearch();
}

/* 扩展通过 videodl:// 把软件叫起来时，走浏览器 --app 这条回退路线的话
   链接会挂在地址栏上（?grab=…）。这里接手投给后端，然后把它从地址栏抹掉，
   免得用户刷新一下又下一遍。Electron 壳那条路是直接把参数交给主进程的，
   不会走到这里。 */
(function () {
  let raw = "";
  try { raw = new URL(location.href).searchParams.get("grab") || ""; } catch (e) { return; }
  if (!raw) return;

  let addUrl = "", referer = "", title = "";
  try {
    const u = new URL(raw);
    if (/^https?:$/i.test(u.protocol)) {
      addUrl = raw;                       // 直接是条链接
    } else {
      addUrl = u.searchParams.get("url") || "";
      referer = u.searchParams.get("referer") || "";
      title = u.searchParams.get("title") || "";
    }
  } catch (e) {
    if (/^https?:\/\//i.test(raw)) addUrl = raw;
  }

  try {
    const clean = new URL(location.href);
    clean.searchParams.delete("grab");
    history.replaceState(null, "", clean.pathname + clean.search + clean.hash);
  } catch (e) {}

  if (!/^https?:\/\//i.test(addUrl)) return;
  fetch("/api/add", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ blocks: [{ text: addUrl, referer, title }] })
  }).catch(() => {});
})();

