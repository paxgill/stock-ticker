const test = require('node:test');
const assert = require('node:assert');
const net = require('net');
const os = require('os');
const path = require('path');
const { EventEmitter } = require('events');
const b = require('./backend');

test('picks another port when the usual one is taken', async () => {
  const busy = net.createServer();
  await new Promise((r) => busy.listen(0, '127.0.0.1', r));
  const taken = busy.address().port;
  const port = await b.freePort(taken);
  assert.notStrictEqual(port, taken);
  busy.close();
});

test('says whether Python or its packages are missing', () => {
  const none = b.findPython([['python3']], () => ({ error: new Error('ENOENT') }));
  assert.strictEqual(none.problem, 'python');
  const bare = b.findPython([['python3']], () => ({ status: 1, stderr: 'x\nModuleNotFoundError: No module named flask' }));
  assert.strictEqual(bare.problem, 'packages');
  assert.match(bare.detail, /flask/);
  assert.match(decodeURIComponent(b.explainPython(none, '/app')), /Python is missing/);
  assert.match(decodeURIComponent(b.explainPython(bare, '/app')), /requirements\.txt/);
  const good = b.findPython([['nope'], ['py', '-3']], (c) => (c === 'py' ? { status: 0 } : { error: new Error('x') }));
  assert.deepStrictEqual(good, { command: ['py', '-3'] });
});

test('error page survives # and escapes html', () => {
  const page = b.errorPage('A # title', ['<img src=x onerror=1>'], null, '# <b>');
  assert.ok(!page.includes('#') && page.startsWith('data:text/html'));
  assert.ok(!decodeURIComponent(page).includes('<img'));
});

test('fails fast when the server exits', async () => {
  const child = new EventEmitter();
  setTimeout(() => child.emit('exit', 1), 50);
  await assert.rejects(b.waitUntilReady(child, 1, 20), /code 1/);
});

test('uses a virtual environment in the project first', () => {
  const list = b.pythonCandidates(path.join(os.tmpdir(), 'no-such-project'), {}, 'linux');
  assert.deepStrictEqual(list[0], ['python3']);
  assert.deepStrictEqual(b.pythonCandidates('/x', { PGSTOCK_PYTHON: '/my/python' }, 'win32')[0], ['/my/python']);
});
