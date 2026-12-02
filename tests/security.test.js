import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import jwt from 'jsonwebtoken';

process.env.NODE_ENV = 'test';
process.env.JWT_SECRET = 'test-secret';

const { default: app } = await import('../index.js');
let server;
let base;
const token = jwt.sign({ _id: 'u1' }, process.env.JWT_SECRET);

before(async () => {
    server = app.listen(0);
    await new Promise((resolve) => server.once('listening', resolve));
    base = `http://127.0.0.1:${server.address().port}`;
});

after(() => server.close());

const upload = (name, type) => {
    const form = new FormData();
    form.append('image', new Blob(['x'], { type }), name);
    return fetch(`${base}/upload`, { method: 'POST', headers: { authorization: `Bearer ${token}` }, body: form });
};

test('car changes require authentication', async () => {
    assert.equal((await fetch(`${base}/cars/1`, { method: 'DELETE' })).status, 403);
    assert.equal((await fetch(`${base}/cars/1`, { method: 'PATCH' })).status, 403);
});

test('upload rejects non-image files', async () => {
    assert.equal((await upload('a.html', 'text/html')).status, 400);
    assert.equal((await upload('a.svg', 'image/svg+xml')).status, 400);
});

test('responses carry security headers', async () => {
    const res = await fetch(`${base}/health`);
    assert.equal(res.headers.get('x-content-type-options'), 'nosniff');
    assert.equal(res.headers.get('x-powered-by'), null);
});

test('cross-origin requests get no CORS headers by default', async () => {
    const res = await fetch(`${base}/health`, { headers: { origin: 'https://evil.example' } });
    assert.equal(res.headers.get('access-control-allow-origin'), null);
});
