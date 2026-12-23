// Desktop window around the Flask app, with a tray icon
const { app, BrowserWindow, Tray, Menu, shell, ipcMain, globalShortcut } = require('electron');
const path = require('path');
const backend = require('./backend');

const COMPACT_WIDTH = 320;
const FULL_WIDTH = 1280;
const HEIGHT = 800;
const NAME = 'PG Stock Analysis';
// The Python code can't run from inside the app archive, so installers put it next to it
const CODE_DIR = app.isPackaged ? path.join(process.resourcesPath, 'backend') : path.join(__dirname, '..');

let win = null;
let tray = null;
let server = null;
let url = null;
let alwaysOnTop = false;
let quitting = false;
let quotes = {};

// An installed copy keeps its data in the user's own folder. From a checkout it shares ./data
// with `python app.py`, so both show the same portfolio.
const dataDir = () => (app.isPackaged ? path.join(app.getPath('userData'), 'data') : path.join(CODE_DIR, 'data'));

function openOutside(link) {
  if (/^https?:\/\//.test(link)) shell.openExternal(link);
}

function createWindow() {
  win = new BrowserWindow({
    width: FULL_WIDTH, height: HEIGHT, minWidth: COMPACT_WIDTH, minHeight: 400,
    backgroundColor: '#101319', title: NAME, show: false, autoHideMenuBar: true,
    icon: path.join(__dirname, 'assets', 'icon.png'),
    webPreferences: { preload: path.join(__dirname, 'preload.js'), contextIsolation: true, nodeIntegration: false, sandbox: true },
  });
  win.once('ready-to-show', () => win.show());
  win.on('closed', () => { win = null; });
  // Closing the window keeps it in the tray
  win.on('close', (e) => {
    if (tray && !quitting) {
      e.preventDefault();
      win.hide();
    }
  });
  win.webContents.setWindowOpenHandler(({ url: link }) => {
    openOutside(link);
    return { action: 'deny' };
  });
  win.webContents.on('will-navigate', (e, link) => {
    if (!url || new URL(link).origin !== new URL(url).origin) {
      e.preventDefault();
      openOutside(link);
    }
  });
}

async function startServer() {
  const found = backend.findPython(backend.pythonCandidates(CODE_DIR));
  if (!found.command || found.problem) return win?.loadURL(backend.explainPython(found, CODE_DIR));
  const port = await backend.freePort();
  server = backend.start(found.command, CODE_DIR, port, dataDir());
  const mine = server;
  try {
    await backend.waitUntilReady(server, port);
    url = `http://127.0.0.1:${port}`;
    updateTray();
    await win?.loadURL(url);
    mine.once('exit', () => { if (!quitting) crashed(mine, 'The server behind the app stopped.'); });
  } catch (e) {
    if (!quitting) crashed(mine, e.message);
  }
}

function crashed(child, why) {
  url = null;
  child.kill();
  win?.loadURL(backend.errorPage('The app couldn\'t start', [why, 'Installing the packages again often fixes it:'],
    `python -m pip install -r "${path.join(CODE_DIR, 'requirements.txt')}"`, child.log));
}

// Tray
function updateTray() {
  if (!tray) return;
  const movers = Object.values(quotes).filter((q) => q && Number.isFinite(q.price) && Number.isFinite(q.pct_change))
    .sort((a, b) => Math.abs(b.pct_change) - Math.abs(a.pct_change)).slice(0, 5)
    .map((q) => ({ enabled: false, label: `${String(q.symbol).padEnd(6)} $${q.price.toFixed(2)}  ${q.pct_change >= 0 ? '+' : ''}${q.pct_change.toFixed(2)}%` }));
  tray.setContextMenu(Menu.buildFromTemplate([
    { label: NAME, enabled: false },
    { type: 'separator' },
    ...(movers.length ? [{ label: 'TOP MOVERS', enabled: false }, ...movers, { type: 'separator' }] : []),
    { label: 'Show / Hide Window', click: toggleWindow },
    { label: 'Always on Top', type: 'checkbox', checked: alwaysOnTop, click: toggleAlwaysOnTop },
    { label: 'Window Size', submenu: [{ label: 'Compact (sidebar)', click: setCompact }, { label: 'Full Dashboard', click: setFull }] },
    { type: 'separator' },
    { label: 'Open Dashboard in Browser', enabled: !!url, click: () => shell.openExternal(url) },
    { type: 'separator' },
    { label: `Quit ${NAME}`, click: () => app.quit() },
  ]));
}

function createTray() {
  try {
    tray = new Tray(path.join(__dirname, 'assets', 'tray-icon.png'));
  } catch (e) {
    console.error('No tray icon:', e.message);          // some Linux desktops have no tray
    return;
  }
  tray.setToolTip(NAME);
  tray.on('click', toggleWindow);
  updateTray();
}

// Window controls
function toggleWindow() {
  if (!win) return;
  if (win.isVisible()) win.hide();
  else { win.show(); win.focus(); }
}

function toggleAlwaysOnTop() {
  alwaysOnTop = !alwaysOnTop;
  win?.setAlwaysOnTop(alwaysOnTop, 'floating');
  updateTray();
  return alwaysOnTop;
}

function setCompact() {
  win?.setSize(COMPACT_WIDTH, HEIGHT);
  win?.show();
}

function setFull() {
  win?.setSize(FULL_WIDTH, HEIGHT);
  win?.center();
  win?.show();
}

ipcMain.handle('toggle-always-on-top', toggleAlwaysOnTop);
ipcMain.handle('get-always-on-top', () => alwaysOnTop);
ipcMain.handle('set-compact', setCompact);
ipcMain.handle('set-full', setFull);
ipcMain.on('quotes-update', (_, q) => {
  quotes = q && typeof q === 'object' ? q : {};
  updateTray();
});

// Start and quit
if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => { win?.show(); win?.focus(); });
  app.whenReady().then(() => {
    createWindow();
    createTray();
    startServer();
    globalShortcut.register('CommandOrControl+Shift+T', toggleWindow);
    app.on('activate', () => { if (!win?.isVisible()) toggleWindow(); });
  });
  app.on('window-all-closed', () => { if (!tray) app.quit(); });      // otherwise it stays in the tray
  app.on('before-quit', () => { quitting = true; });
  app.on('will-quit', () => {
    globalShortcut.unregisterAll();
    server?.kill();
  });
}
