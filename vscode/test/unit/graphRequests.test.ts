import assert from 'node:assert/strict';
import { test } from 'node:test';
import { GraphRequests } from '../../src/graphRequests';

function harness() {
  const pending: { args: string[]; resolve: (value: unknown) => void; reject: (error: Error) => void }[] = [];
  const published: unknown[] = [];
  const errors: unknown[] = [];
  const requests = new GraphRequests(args => new Promise((resolve, reject) => pending.push({ args, resolve, reject })),
    message => published.push(message), error => errors.push(error));
  return { requests, pending, published, errors };
}

test('an old failure or reply cannot overwrite a newer impact or clear', async () => {
  const { requests, pending, published, errors } = harness();
  const a = requests.select('a');
  const b = requests.select('b');
  const clear = requests.select();
  pending[2].resolve('plain'); await clear;
  pending[1].reject(new Error('old')); await b;
  pending[0].resolve('old data'); await a;
  assert.deepEqual(published, [{ type: 'data', payload: 'plain' }]);
  assert.deepEqual(errors, []);
});

test('missing selection retries plain; a failed retry clears stale data', async () => {
  const { requests, pending, published, errors } = harness();
  const failed = requests.select('missing');
  pending[0].reject(new Error('missing'));
  await Promise.resolve();
  assert.deepEqual(pending[1].args, ['export', 'json']);
  const error = new Error('unavailable');
  pending[1].reject(error); await failed;
  assert.deepEqual(published, [{ type: 'stale' }, { type: 'stale' }]);
  assert.deepEqual(errors, [error]);
  const next = requests.refresh();
  assert.deepEqual(pending[2].args, ['export', 'json']);
  pending[2].resolve('fresh'); await next;
  assert.deepEqual(published.at(-1), { type: 'data', payload: 'fresh' });
});

test('disposal ignores a pending reply', async () => {
  const { requests, pending, published } = harness();
  const result = requests.refresh();
  requests.dispose(); pending[0].resolve('old'); await result;
  assert.deepEqual(published, []);
});
