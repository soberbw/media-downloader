const { app, BrowserWindow, ipcMain, shell, nativeImage, screen, Tray, Menu, dialog } = require('electron');
const { pathToFileURL } = require('url');
const path = require('path');
const fs = require('fs');
const os = require('os');

let win = null;
let notifyWin = null;
let notifyTimer = null;
let notifyDir = "";      // 这一批下到哪个目录，点卡片时直接开它
let currentUrl = "";     // 页面现在连的服务地址
let tray = null;         // 常驻后台时的托盘图标
let backgroundRun = false;   // 设置里的「关窗口后常驻后台」
let closeAction = '';        // 关窗时还有任务在跑：'' 问一次 / 'tray' 缩后台 / 'exit' 直接退
let askingClose = false;     // 正在问「缩后台还是退出」，别弹出两个框
let quitting = false;        // 真退出（不是缩托盘），关闭事件放行
let recovering = false;      // 后台更新换服务时，自动把窗口接回新服务
let pageStuck = false;       // 页面加载失败 / 渲染进程挂了 / 长时间无响应：点图标时强制接回来

/* 数据目录：和 paths.py 的 data_dir() 同一套规则，用来读配置、找端口便签 */
function dataDir() {
  const env = (process.env.VDL_DATA_DIR || '').trim();
  if (env) return path.resolve(env);
  if (process.platform === 'darwin') {
    return path.join(os.homedir(), 'Library', 'Application Support', 'VideoDL');
  }
  return path.join(__dirname, '..');
}

function readCfgFile() {
  try {
    return JSON.parse(fs.readFileSync(path.join(dataDir(), 'config.json'), 'utf8')) || {};
  } catch (e) {
    return {};
  }
}

/* 服务端「无感重启」的便签：有它在，说明这次拉起是新版装的，不是用户点了图标。
   这时只把已有窗口切到新服务，不抢焦点、不把缩在托盘里的窗口弹出来。 */
function restartMarkPath() {
  return path.join(dataDir(), '.silent-restart');
}
function readRestartMark() {
  try {
    const age = Date.now() - fs.statSync(restartMarkPath()).mtimeMs;
    return age >= 0 && age < 180000;      // 3 分钟内才算，旧便签别误伤
  } catch (e) {
    return false;
  }
}
function clearRestartMark() {
  try { fs.unlinkSync(restartMarkPath()); } catch (e) {}
}
function readPortHint() {
  try {
    const p = parseInt(fs.readFileSync(path.join(dataDir(), '.runtime-port'), 'ascii').trim(), 10);
    return (p >= 8765 && p < 8785) ? p : 0;
  } catch (e) {
    return 0;
  }
}

function appUrl() {
  const args = process.argv.slice(app.isPackaged ? 1 : 2);
  const url = args.find((a) => /^https?:\/\//.test(a)) || process.env.VDL_URL || 'http://127.0.0.1:8765/';
  return url + (url.includes('?') ? '&' : '?') + 'shell=electron';
}

function originOf(u) {
  try { return new URL(u).origin; } catch (e) { return ''; }
}

/* 后台窗口状态 / 退出通知都发给当前服务。发不出去就算了，不能影响界面 */
function tellServer(pathname, body) {
  const o = originOf(currentUrl || appUrl());
  if (!o) return Promise.resolve();
  try {
    return fetch(o + pathname, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body || {}),
    }).catch(() => {});
  } catch (e) {
    return Promise.resolve();
  }
}

/* ---------- 窗口变大/还原后，页面尺寸偶尔不跟手 ----------
   现象（用户截图）：窗口已经是 1220×880，页面却还画在左上角 820×620，
   右边和下边一大片只有窗口底色，看着像卡死。
   原因：Chromium 的视图尺寸是异步跟窗口的。窗口在后台、被遮挡、或正在
   最大化动画里时，渲染会被节流，那一帧尺寸更新丢掉之后就一直停在旧尺寸——
   除非有东西逼它重画。页面本身是静态的，没有动画，不会自己醒。
   做法：窗口状态一变，等它落定，再比一次「网页自报的 innerWidth/Height」
   和「窗口真实内容尺寸」。对不上就强制整窗重绘；还对不上就 1px 抖一下，
   把视图尺寸顶回去（只抖一次，用户看不出来，也不会来回闪）。 */
let healTimer = null;
let lastHeal = 0;
let nudging = false;

function healViewSize(allowNudge) {
  if (!win || win.isDestroyed()) return;
  if (win.webContents.isLoading()) return;
  const now = Date.now();
  if (now - lastHeal < 700) return;     // 连着触发时别反复折腾
  lastHeal = now;

  const [cw, ch] = win.getContentSize();
  win.webContents
    .executeJavaScript('[window.innerWidth, window.innerHeight]', true)
    .then((size) => {
      const [iw, ih] = size || [];
      if (!win || win.isDestroyed() || !iw || !ih) return;
      if (Math.abs(iw - cw) <= 4 && Math.abs(ih - ch) <= 4) return;  // 尺寸是对的
      try { win.webContents.invalidate(); } catch (e) {}
      if (!allowNudge || nudging) return;
      nudging = true;
      setTimeout(() => {
        nudging = false;
        if (!win || win.isDestroyed()) return;
        try {
          win.setContentSize(cw - 1, ch);   // 抖一下，逼 Chromium 重走 view resize
          win.setContentSize(cw, ch);
        } catch (e) {}
      }, 120);
    })
    .catch(() => {});
}

function scheduleHeal(allowNudge) {
  clearTimeout(healTimer);
  healTimer = setTimeout(() => healViewSize(allowNudge !== false), 90);
}

function createWindow() {
  win = new BrowserWindow({
    width: 1220,
    height: 880,
    minWidth: 860,
    minHeight: 600,
    frame: false,               // 没有系统标题栏，也没有系统边框
    // 和页面壁纸同一个米黄，加载完成前不会闪一下别的颜色
    backgroundColor: '#f4f3ee',
    show: false,
    icon: nativeImage.createFromPath(path.join(__dirname, '..', 'web', 'img', 'favicon-64.png')),
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      spellcheck: false,
      // 窗口被别的窗口压住 / 最小化时，Chromium 默认会「节流」渲染。
      // 这时候如果正好在改窗口大小，它可能只画了一半就停住：
      // 页面还是旧的 820×620，右边和下边只剩窗口底色 —— 就是「卡成一小块」。
      backgroundThrottling: false,
    },
  });

  win.once('ready-to-show', () => {
    win.show();
    healViewSize();
  });
  /* 点 × 的几种情况：
     ① 开了「常驻后台」：只是把窗口藏起来，下载继续在后台跑（托盘图标点一下回来）；
     ② 没开后台、还有任务没下完：先问一句「缩到后台继续 / 仍然退出」，记住选择；
     ③ 没开后台、也没任务在跑：直接退出。 */
  win.on('close', (e) => {
    if (quitting) return;
    if (backgroundRun || closeAction === 'tray') {
      if (!backgroundRun) setBackgroundRun(true);
      e.preventDefault();
      win.hide();
      tellServer('/api/winstate', { hidden: true });
      return;
    }
    if (closeAction === 'exit') return;
    e.preventDefault();
    askCloseWithTasks();
  });
  win.on('minimize', () => tellServer('/api/winstate', { hidden: true }));
  win.on('restore', () => tellServer('/api/winstate', { hidden: false }));
  /* 主窗关掉就必须退进程。下载通知是隐藏的 BrowserWindow，
     它不关的话 window-all-closed 永远不触发，进程就变成没窗口的空壳，
     还占着单实例锁 —— 再点图标只会把新进程转交给这个空壳，什么都看不见。 */
  win.on('closed', () => {
    win = null;
    clearTimeout(healTimer);
    if (notifyWin && !notifyWin.isDestroyed()) notifyWin.close();
    app.quit();
  });
  currentUrl = appUrl();
  win.loadURL(currentUrl);

  // 站外链接交给系统浏览器；登录本来就在 Chrome 里做，扩展照常同步 cookie
  win.webContents.setWindowOpenHandler(({ url }) => {
    shell.openExternal(url);
    return { action: 'deny' };
  });

  // 尺寸可能跟丢的几个时刻：拖边缘、最大化/还原、从最小化回来、换屏（DPI 变）、重新激活
  ['resize', 'restore', 'maximize', 'unmaximize', 'enter-full-screen', 'leave-full-screen']
    .forEach((ev) => win.on(ev, () => scheduleHeal(true)));
  win.on('show', () => { scheduleHeal(true); tellServer('/api/winstate', { hidden: false }); });
  win.on('focus', () => scheduleHeal(false));   // 回到窗口时只重绘，不动尺寸
  win.webContents.on('did-finish-load', () => { pageStuck = false; scheduleHeal(true); });
  /* 页面变空白 / 卡死的三种情况，以前只留下一个米黄空窗，再点桌面图标也只是把空窗
     顶到前面，永远回不来。现在自动重连重载；重连期间用户再点图标也能立刻接回来。 */
  win.webContents.on('did-fail-load', (_e, code, _d, _u, isMainFrame) => {
    if (!isMainFrame || code === -3) return;   // -3 是主动中止（马上下一次导航），不算失败
    pageStuck = true;
    if (!recovering) recoverPage();
  });
  win.webContents.on('render-process-gone', () => {
    pageStuck = true;
    if (!recovering) recoverPage();
  });
  win.webContents.on('unresponsive', () => {
    pageStuck = true;
    try { win.webContents.reload(); } catch (e) {}
  });
  win.webContents.on('responsive', () => { pageStuck = false; });
  // 双击拖拽区 / Win+↑ / 贴边分屏 也会最大化，这时按钮图标得跟着变
  const syncMaxState = () => {
    if (!win || win.isDestroyed()) return;
    win.webContents.send('win:max-state', win.isMaximized() ? '❐' : '□');
  };
  win.on('maximize', syncMaxState);
  win.on('unmaximize', syncMaxState);
  try {
    screen.on('display-metrics-changed', () => scheduleHeal(true));
  } catch (e) {}
}

/* ---------- 下载完成通知：自己画一张卡片，不用系统 toast ----------
   浏览器 Notification API 在 Electron 里会以 electron.app.Electron 的名义弹，
   灰底白框、字形也跟软件不搭。这里用无边框小窗，视觉跟主界面同一套。 */
const NOTIFY_CARD_W = 354;      // 卡片本体，跟 notify.html 的 .card 一致
const NOTIFY_CARD_H = 88;
const NOTIFY_PAD_L = 20;        // 窗口比卡片多出来的透明留白，专门给阴影用
const NOTIFY_PAD_R = 20;
const NOTIFY_PAD_T = 13;
const NOTIFY_PAD_B = 27;
const NOTIFY_W = NOTIFY_CARD_W + NOTIFY_PAD_L + NOTIFY_PAD_R;   // 394
const NOTIFY_H = NOTIFY_CARD_H + NOTIFY_PAD_T + NOTIFY_PAD_B;   // 128
const NOTIFY_GAP = 8;           // 窗口贴屏幕边的距离（卡片实际离边 28px）

function hideNotify() {
  if (!notifyWin || notifyWin.isDestroyed()) return;
  clearTimeout(notifyTimer);
  notifyWin.webContents.send('notify:hide');
  notifyTimer = setTimeout(() => {
    if (notifyWin && !notifyWin.isDestroyed()) notifyWin.hide();
  }, 320);                       // 等淡出动画走完再隐形，别硬切
}

function showNotify(n, dir) {
  const count = Math.max(1, Number(n) || 1);
  notifyDir = typeof dir === "string" ? dir : "";

  if (!notifyWin || notifyWin.isDestroyed()) {
    notifyWin = new BrowserWindow({
      width: NOTIFY_W,
      height: NOTIFY_H,
      frame: false,
      transparent: true,
      hasShadow: false,          // 阴影由页面自己画，系统再叠一层会脏
      resizable: false,
      movable: false,
      minimizable: false,
      maximizable: false,
      alwaysOnTop: true,
      skipTaskbar: true,
      focusable: false,          // 弹通知不抢正在打字的光标
      show: false,
      webPreferences: {
        preload: path.join(__dirname, 'notify-preload.js'),
        contextIsolation: true,
        nodeIntegration: false,
      },
    });
    notifyWin.on('closed', () => {
      notifyWin = null;
      clearTimeout(notifyTimer);
    });
  }

  // 贴在主窗口所在屏幕的右下角；主窗口没了就用主屏。
  // 窗口比卡片大，所以按「卡片右下角离屏幕 28px」反推窗口位置。
  const ref = win && !win.isDestroyed() ? win.getBounds() : { x: 0, y: 0, width: 1, height: 1 };
  const area = screen.getDisplayMatching(ref).workArea;
  notifyWin.setBounds({
    x: area.x + area.width - NOTIFY_W - NOTIFY_GAP,
    y: area.y + area.height - NOTIFY_H - NOTIFY_GAP,
    width: NOTIFY_W,
    height: NOTIFY_H,
  });

  const url = pathToFileURL(path.join(__dirname, 'notify.html'));
  url.searchParams.set('n', String(count));
  notifyWin.loadURL(url.href);
  notifyWin.showInactive();

  clearTimeout(notifyTimer);
  notifyTimer = setTimeout(hideNotify, 6400);
}

ipcMain.on('notify:show', (_, n, dir) => showNotify(n, dir));
ipcMain.on('notify:close', hideNotify);
ipcMain.on('notify:open', () => {
  hideNotify();
  /* 文件夹直接在壳里打开，不再绕回页面去点「下载目录」：
     ① 页面没回话、或它正忙着渲染时，点了也不会有反应；
     ② 原来紧跟着 win.focus() 会把主窗口顶到前面，资源管理器反而开在它后面，
        用户看到的就是「点了没跳转」。
     壳里开完就完事，主窗口该最小化就让它最小化。 */
  if (notifyDir && fs.existsSync(notifyDir)) {
    shell.openPath(notifyDir).then((err) => {
      if (err && win && !win.isDestroyed()) win.webContents.send('notify:open-dir');
    });
    return;
  }
  // 老页面没带目录过来时，退回原来的路子
  if (win && !win.isDestroyed()) {
    win.webContents.send('notify:open-dir');
    if (win.isMinimized()) win.restore();
    win.focus();
  }
});

ipcMain.on('win:min', (e) => e.sender.getOwnerBrowserWindow()?.minimize());
ipcMain.on('win:max', (e) => {
  const w = e.sender.getOwnerBrowserWindow();
  if (!w) return;
  if (w.isMaximized()) w.unmaximize();
  else w.maximize();
  e.reply('win:max-state', w.isMaximized() ? '❐' : '□');
});
ipcMain.on('win:close', (e) => e.sender.getOwnerBrowserWindow()?.close());
ipcMain.on('win:max-state', (e) => e.sender.getOwnerBrowserWindow()?.isMaximized());

/* ---------- 关窗前问一句：还有任务在跑时，别一声不响把进度丢了 ---------- */
async function runningTaskCount() {
  try {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 900);
    const o = originOf(currentUrl || appUrl());
    if (!o) { clearTimeout(timer); return 0; }
    const r = await fetch(o + '/api/state', { signal: ctrl.signal });
    clearTimeout(timer);
    if (!r.ok) return 0;
    const j = await r.json();
    return (j.tasks || []).filter(
      (t) => t.status === 'running' || t.status === 'queued' || t.status === 'paused').length;
  } catch (e) {
    return 0;       // 服务没应答就别拦着人退出
  }
}

async function askCloseWithTasks() {
  if (askingClose || !win || win.isDestroyed()) return;
  askingClose = true;
  try {
    const n = await runningTaskCount();
    if (!n) { quitting = true; win.close(); return; }
    const r = await dialog.showMessageBox(win, {
      type: 'question',
      buttons: ['缩到后台继续', '仍然退出'],
      defaultId: 0,
      cancelId: 0,
      title: '还有任务没下完',
      message: '还有 ' + n + ' 个任务没下完',
      detail: '缩到后台的话，下载会接着跑，右下角托盘图标点一下就能回来。',
      checkboxLabel: '记住我的选择，下次不再问',
      checkboxChecked: false,
      noLink: true,
    });
    if (r.response === 0) {
      setBackgroundRun(true);       // 托盘出来，窗口藏起来，下载继续
      if (r.checkboxChecked) {
        closeAction = 'tray';
        tellServer('/api/config', { close_action: 'tray', background: true });
      }
      if (win && !win.isDestroyed()) win.hide();
      tellServer('/api/winstate', { hidden: true });
    } else {
      if (r.checkboxChecked) {
        closeAction = 'exit';
        tellServer('/api/config', { close_action: 'exit' });
      }
      quitting = true;
      if (win && !win.isDestroyed()) win.close();
    }
  } finally {
    askingClose = false;
  }
}

/* ---------- 常驻后台：关闭窗口 → 缩到托盘，下载继续跑 ---------- */
function trayImage() {
  let img = nativeImage.createFromPath(path.join(__dirname, '..', 'web', 'img', 'favicon-32.png'));
  if (img.isEmpty()) {
    img = nativeImage.createFromPath(path.join(__dirname, '..', 'web', 'img', 'favicon-64.png'));
  }
  if (process.platform === 'win32') img = img.resize({ width: 16, height: 16 });
  return img;
}

function showMain() {
  if (!win || win.isDestroyed()) return;
  if (win.isMinimized()) win.restore();
  if (!win.isVisible()) win.show();
  win.focus();
  tellServer('/api/winstate', { hidden: false });
  // 空窗 / 卡死的窗口已经没法自己好了：摆到前面后顺手把页面接回来
  if (pageStuck) {
    pageStuck = false;
    if (!recovering) recoverPage();
  }
}

function destroyTray() {
  if (!tray) return;
  try { tray.destroy(); } catch (e) {}
  tray = null;
}

function ensureTray() {
  if (tray) return;
  try {
    tray = new Tray(trayImage());
    tray.setToolTip('音视频下载器 · 后台运行中');
    tray.setContextMenu(Menu.buildFromTemplate([
      { label: '打开主界面', click: () => showMain() },
      { type: 'separator' },
      { label: '退出', click: () => { quitApp(); } },
    ]));
    tray.on('click', () => showMain());
    tray.on('double-click', () => showMain());
  } catch (e) {
    tray = null;
  }
}

function setBackgroundRun(on) {
  const next = !!on;
  if (next === backgroundRun) return;
  backgroundRun = next;
  if (backgroundRun) {
    ensureTray();
  } else {
    destroyTray();
    // 原来是缩在托盘里的状态被关掉了：窗口还藏着就放出来，免得找不到
    if (win && !win.isDestroyed() && !win.isVisible()) showMain();
  }
}

/* 真退出：先让服务端走正常退出流程（会顺手换上已下好的新版），再关壳 */
async function quitApp() {
  if (quitting) {
    try { app.quit(); } catch (e) {}
    return;
  }
  quitting = true;
  destroyTray();
  try {
    await Promise.race([
      tellServer('/api/quit_now', {}),
      new Promise((r) => setTimeout(r, 900)),
    ]);
  } catch (e) {}
  app.quit();
}

/* 后台更新时服务会先退出、换完文件再拉起新服务。窗口这边轮询失败几次后
   调进来：盯着新服务起来，把窗口接过去（缩在托盘里也保持隐藏，不打扰人）。 */
async function pingPort(port) {
  try {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 450);
    const r = await fetch('http://127.0.0.1:' + port + '/api/ping', { signal: ctrl.signal });
    clearTimeout(timer);
    if (!r.ok) return false;
    const j = await r.json();
    return !!(j && j.ok);
  } catch (e) {
    return false;
  }
}

async function findServerPort() {
  const hint = readPortHint();
  const ports = [];
  if (hint) ports.push(hint);
  for (let p = 8765; p < 8785; p++) if (p !== hint) ports.push(p);
  for (const p of ports) {
    if (await pingPort(p)) return p;
  }
  return 0;
}

function recoverPage() {
  if (recovering || !win || win.isDestroyed()) return;
  recovering = true;
  const started = Date.now();
  const tick = async () => {
    if (!win || win.isDestroyed()) { recovering = false; return; }
    if (Date.now() - started > 120000) { recovering = false; return; }
    const port = await findServerPort();
    if (port) {
      recovering = false;
      const u = 'http://127.0.0.1:' + port + '/?shell=electron';
      if (u === currentUrl) {
        try { win.webContents.reload(); } catch (e) {}
      } else {
        currentUrl = u;
        try { win.loadURL(u); } catch (e) {}
      }
      return;
    }
    setTimeout(tick, 1400);
  };
  setTimeout(tick, 600);
}

ipcMain.on('bg:set', (_, on) => setBackgroundRun(on));
ipcMain.on('app:quit', () => { quitApp(); });
ipcMain.on('app:recover', () => recoverPage());

/* 只允许一个实例。
   浏览器扩展用 videodl:// 唤起软件时，系统会再起一个进程；那个进程只负责
   把已经在跑的窗口顶到前面然后自己退出。不加这把锁的话，会开出第二个窗口，
   两个窗口对着同一个后端，用户看着就像软件被开重了。 */
const SILENT_RESTART = readRestartMark();
const gotLock = app.requestSingleInstanceLock(SILENT_RESTART ? { silentRestart: true } : {});

if (!gotLock) {
  app.quit();
} else {
  app.on('second-instance', (_ev, argv, _cwd, extra) => {
    /* 更新器拉起的新版是「无感重启」：旧窗口不能停在已经断掉的老页面上，
       直接把现有窗口切到新服务；缩在托盘里也保持隐藏、不抢焦点。 */
    const silent = !!((extra && extra.silentRestart) || readRestartMark());
    if (silent) {
      clearRestartMark();
      const raw = ((argv || []).find((a) => /^https?:\/\//.test(a))) || '';
      if (raw && win && !win.isDestroyed()) {
        const u = raw + (raw.includes('?') ? '&' : '?') + 'shell=electron';
        if (u === currentUrl) {
          try { win.webContents.reload(); } catch (e) {}
        } else {
          currentUrl = u;
          try { win.loadURL(u); } catch (e) {}
        }
        return;
      }
    }
    // 万一还是留下了空壳进程，再来一次启动就重建窗口，别再静默返回
    if (!win || win.isDestroyed()) { createWindow(); return; }
    showMain();
  });

  app.on('before-quit', () => { quitting = true; });

  app.whenReady().then(() => {
    clearRestartMark();
    const cfg0 = readCfgFile();
    backgroundRun = cfg0.background !== false;   // 默认常驻后台；用户明确关掉才不常驻
    closeAction = cfg0.close_action || '';   // 上次记住的「关窗怎么办」
    if (backgroundRun) ensureTray();
    createWindow();
  });
  app.on('activate', () => {
    if (!win || win.isDestroyed()) createWindow();
    else showMain();
  });
  app.on('window-all-closed', () => app.quit());
}
