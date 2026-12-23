// Finds Python, starts the Flask server and waits for it. No Electron in here, so
// `npm test` can test it.
const { spawn, spawnSync } = require('child_process');
const fs = require('fs');
const http = require('http');
const net = require('net');
const path = require('path');

// The page's settings are saved per address, so try to keep the same port every time.
// Not 5000, because macOS uses that for AirPlay.
const USUAL_PORT = 51737;

function listen(port) {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.once('error', reject);
    server.listen(port, '127.0.0.1', () => {
      const got = server.address().port;
      server.close(() => resolve(got));
    });
  });
}

const freePort = (wanted = USUAL_PORT) => listen(wanted).catch(() => listen(0));

// Python commands to try, a virtual environment in the project first
function pythonCandidates(dir, env = process.env, platform = process.platform) {
  const win = platform === 'win32';
  const inVenv = (v) => (win ? path.join(v, 'Scripts', 'python.exe') : path.join(v, 'bin', 'python'));
  const venvs = [env.VIRTUAL_ENV, path.join(dir, '.venv'), path.join(dir, 'venv')].filter(Boolean).map(inVenv);
  return [
    ...(env.PGSTOCK_PYTHON ? [[env.PGSTOCK_PYTHON]] : []),
    ...venvs.filter((p) => fs.existsSync(p)).map((p) => [p]),
    ...(win ? [['py', '-3'], ['python']] : [['python3'], ['python'], ['/opt/homebrew/bin/python3'], ['/usr/local/bin/python3']]),
  ];
}

// Returns {command} for the first Python that can run the app, or {problem, detail}
function findPython(candidates, run = spawnSync) {
  let seen = null;
  for (const command of candidates) {
    const r = run(command[0], [...command.slice(1), '-c',
      'import sys; assert sys.version_info >= (3, 12), "Python " + sys.version.split()[0] + " is too old"; import flask, flask_sqlalchemy, pandas, yfinance'],
    { encoding: 'utf8', timeout: 60000, windowsHide: true });
    if (r.status === 0) return { command };
    if (!r.error && !seen) seen = { command, detail: (r.stderr || '').trim().split('\n').pop() };
  }
  return seen ? { problem: 'packages', command: seen.command, detail: seen.detail } : { problem: 'python', detail: '' };
}

function start(command, dir, port, dataDir) {
  fs.mkdirSync(dataDir, { recursive: true });
  const child = spawn(command[0], [...command.slice(1), 'app.py'], {
    cwd: dir,
    env: {
      ...process.env, HOST: '127.0.0.1', PORT: String(port), PGSTOCK_DATA_DIR: dataDir,
      PYTHONUNBUFFERED: '1', PYTHONDONTWRITEBYTECODE: '1', PYTHONIOENCODING: 'utf-8',
      PGSTOCK_EXIT_ON_EOF: '1',           // so it can't outlive this process, even after a crash
    },
    stdio: ['pipe', 'pipe', 'pipe'],
    windowsHide: true,
  });
  child.log = '';
  const keep = (chunk) => { child.log = (child.log + chunk).slice(-8000); };
  child.stdout.on('data', keep);
  child.stderr.on('data', keep);
  return child;
}

function health(port) {
  return new Promise((resolve) => {
    const req = http.get({ host: '127.0.0.1', port, path: '/api/health', timeout: 2000 }, (res) => {
      let text = '';
      res.on('data', (c) => { text += c; });
      res.on('end', () => {
        try { resolve(res.statusCode === 200 && 'yfinance_age_s' in JSON.parse(text)); } catch { resolve(false); }
      });
    });
    req.on('timeout', () => req.destroy());
    req.on('error', () => resolve(false));
  });
}

// Resolves when the server answers. Rejects as soon as it exits, or after the time is up.
async function waitUntilReady(child, port, seconds = 60) {
  let ended = null;
  child.once('error', (e) => { ended = e.message; });
  child.once('exit', (code) => { ended = `It stopped with code ${code}.`; });
  for (let i = 0; i < seconds * 4; i++) {
    if (ended) throw new Error(ended);
    if (await health(port)) return;
    await new Promise((r) => setTimeout(r, 250));
  }
  throw new Error(`It didn't answer within ${seconds} seconds.`);
}

const escapeHtml = (s) => String(s).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

// A page as a data: URL. Everything is encoded, since a bare # would cut it off.
function errorPage(title, lines, command, detail) {
  const html = `<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>${escapeHtml(title)}</title><style>
    body { background: #101319; color: #e9e4d8; font: 16px/1.5 system-ui, sans-serif; padding: 48px; max-width: 640px; margin: auto }
    h1 { color: #e8a33d; font-size: 22px } pre { background: #1a1f29; padding: 12px; overflow-x: auto; white-space: pre-wrap }
    </style></head><body><h1>${escapeHtml(title)}</h1>${lines.map((l) => `<p>${escapeHtml(l)}</p>`).join('')}
    ${command ? `<pre>${escapeHtml(command)}</pre>` : ''}<p>Then close this from the tray icon and open it again.</p>
    ${detail ? `<details><summary>Details</summary><pre>${escapeHtml(detail)}</pre></details>` : ''}</body></html>`;
  return 'data:text/html;charset=utf-8,' + encodeURIComponent(html);
}

function explainPython(found, dir) {
  if (found.problem === 'python') {
    return errorPage('Python is missing', ['This app runs on Python, and it couldn\'t find it on this computer.',
      'Install Python 3.12 or newer from python.org. On Windows, tick "Add python.exe to PATH". Then run this once:'],
    `python -m pip install -r "${path.join(dir, 'requirements.txt')}"`, found.detail);
  }
  return errorPage('Python needs a few packages', ['Python is installed, but it can\'t run the app yet. Run this once in a terminal:'],
    `${found.command.map((c) => (/\s/.test(c) ? `"${c}"` : c)).join(' ')} -m pip install -r "${path.join(dir, 'requirements.txt')}"`, found.detail);
}

module.exports = { USUAL_PORT, freePort, pythonCandidates, findPython, start, health, waitUntilReady, errorPage, explainPython };
