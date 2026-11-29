import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';

process.env.NODE_ENV = 'test';
process.env.GIT_COMMIT = 'abc1234';
process.env.BUILT_AT = '2026-01-02T03:04:05Z';

const { default: app } = await import('../index.js');
let server;
let base;

before(async () => {
    server = app.listen(0);
    await new Promise((resolve) => server.once('listening', resolve));
    base = `http://127.0.0.1:${server.address().port}`;
});

after(() => server.close());

test('GET /version returns build metadata without authentication', async () => {
    const response = await fetch(`${base}/version`);

    assert.equal(response.status, 200);
    assert.deepEqual(await response.json(), {
        commit: 'abc1234',
        builtAt: '2026-01-02T03:04:05Z',
        environment: 'test',
    });
});
