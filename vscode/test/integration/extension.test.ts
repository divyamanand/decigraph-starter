import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import * as path from 'node:path';
import * as vscode from 'vscode';
import type { Api } from '../../src/extension';

const workspace = process.env.DECIGRAPH_TEST_WORKSPACE!;
const python = process.env.DECIGRAPH_PYTHON!;
const payments = vscode.Uri.file(path.join(workspace, 'src', 'shop', 'payments.py'));

function cli(...args: string[]): any {
  const env = { ...process.env };
  delete env.CLAUDECODE;
  return JSON.parse(execFileSync(python, ['-m', 'decigraph', ...args, '--root', workspace, '--json'], { env, encoding: 'utf8' }));
}

async function until<T>(read: () => T | PromiseLike<T>, ok: (value: T) => boolean, what: string): Promise<T> {
  for (let attempt = 0; attempt < 100; attempt++) {
    const value = await read();
    if (ok(value)) { return value; }
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  throw new Error('timed out waiting for ' + what);
}

describe('DeciGraph extension', () => {
  let api: Api;

  before(async () => {
    const extension = vscode.extensions.getExtension<Api>('decigraph.decigraph')!;
    assert.ok(extension, 'extension is installed');
    api = await extension.activate();
  });

  it('activates on a repository that has decisions', () => {
    assert.equal(api.root(), workspace);
    assert.equal(api.status()?.you, 'human:ben@shop.example', 'acts as the Git user even inside an agent shell');
  });

  it('groups decisions with what needs the reader first', () => {
    const groups = api.groups().map((group) => [group.label, group.items.map((item) => item.title)]);
    // The current reader sponsors the GraphQL proposal. It is not awaiting their approval.
    assert.deepEqual(groups[0], ['Agent decisions to confirm', ['Retry payment provider calls with backoff']]);
    assert.deepEqual(groups[1], ['Proposed, waiting for others', ['Offer GraphQL next to REST']]);
    assert.deepEqual(groups.slice(2).map((group) => group[0]), ['Accepted', 'Rejected', 'Superseded']);
  });

  it('shows how many decisions govern a file as a code lens', async () => {
    await vscode.window.showTextDocument(payments);
    const lenses = await until(
      () => vscode.commands.executeCommand<vscode.CodeLens[]>('vscode.executeCodeLensProvider', payments, 5),
      (found) => found.some((lens) => lens.command?.command === 'decigraph.fileDecisions'), 'code lens');
    const lens = lenses.find((item) => item.command?.command === 'decigraph.fileDecisions')!;
    assert.equal(lens.command!.title, '3 decisions govern this file');
    assert.equal(lens.range.start.line, 0);
  });

  it('explains a line on hover and at the end of the current line', async () => {
    const line = 14;  // inside the retry loop
    const hovers = await vscode.commands.executeCommand<vscode.Hover[]>('vscode.executeHoverProvider', payments, new vscode.Position(line - 1, 4));
    const text = hovers.flatMap((hover) => hover.contents).map((content) => (content as vscode.MarkdownString).value ?? String(content)).join('\n');
    assert.match(text, /Why this line/);
    assert.match(text, /Retry payment provider calls with backoff/);
    assert.match(text, /by Ben Okoro on 2026-10-05/);
    assert.match(text, /Also governing this file/);
    assert.match(text, /Payments are idempotent by request key/);
    assert.equal(await api.annotation(payments, line), 'Decision: Retry payment provider calls with backoff (agent, unconfirmed) · Ben Okoro');
    assert.equal(await api.annotation(payments, 1), 'Decision: Payments are idempotent by request key · Chen Wei');
    const readme = vscode.Uri.file(path.join(workspace, 'README.md'));
    // The README came in with the first commit, whose decision has since been replaced: the note says so.
    assert.equal(await api.annotation(readme, 1), 'Decision: Store orders in SQLite (superseded) · Asha Rao');
    assert.equal(await api.annotation(vscode.Uri.file(path.join(workspace, '.gitignore')), 99), undefined);
  });

  it('opens the graph and loads the decisions into it', async () => {
    await vscode.commands.executeCommand('decigraph.showGraph');
    assert.equal(api.graphOpen(), true);
    await until(() => api.graphMessages(), (messages) => messages.some((message: any) => message.type === 'ready'), 'the graph page to start');
    await vscode.commands.executeCommand('decigraph.showDecision', api.groups()[0].items[0].id);
    assert.equal(api.graphOpen(), true);
  });

  it('loads, clears, and recovers a failed impact selection through the graph receiver', async () => {
    const id = api.groups()[0].items[0].id;
    await api.graphMessage({ type: 'impact', id });
    const impacted = api.graphResponse() as any;
    assert.equal(impacted.type, 'data');
    assert.equal(impacted.payload.impact.subject_id, id);
    await api.graphMessage({ type: 'clearImpact' });
    assert.equal((api.graphResponse() as any).payload.impact, undefined);
    await api.graphMessage({ type: 'impact', id: 'dec_' + 'f'.repeat(32) });
    const recovered = api.graphResponse() as any;
    assert.equal(recovered.type, 'data');
    assert.equal(recovered.payload.impact, undefined);
    assert.ok(recovered.payload.nodes.length);
  });

  it('confirms an agent decision as the person, and the views follow', async () => {
    const retry = api.groups().find((group) => group.label === 'Agent decisions to confirm')!.items[0];
    assert.equal(await vscode.commands.executeCommand('decigraph.confirm', retry.id), true);
    const shown = cli('show', retry.id);
    assert.equal(shown.decision.approval.confirmed_by, 'human:ben@shop.example');
    assert.deepEqual(api.groups().map((group) => group.label), ['Proposed, waiting for others', 'Accepted', 'Rejected', 'Superseded']);
    assert.equal(await api.annotation(payments, 14), 'Decision: Retry payment provider calls with backoff · Ben Okoro');
  });

  it('accepts, rejects and proposes through commands', async () => {
    const graphql = api.groups().find((group) => group.label === 'Proposed, waiting for others')!.items[0];
    assert.equal(await vscode.commands.executeCommand('decigraph.reject', graphql.id, 'A screens endpoint covers it'), true);
    assert.equal(cli('show', graphql.id).decision.status, 'rejected');
    assert.equal(await vscode.commands.executeCommand('decigraph.propose', { title: 'Log in JSON', summary: 'All services log JSON lines.', path: 'src/shop' }), true);
    const proposed = api.groups()[0];
    assert.deepEqual([proposed.label, proposed.items.map((item) => item.title)], ['Proposed, waiting for others', ['Log in JSON']]);
    assert.equal(await vscode.commands.executeCommand('decigraph.accept', proposed.items[0].id), true);
    assert.equal(cli('show', proposed.items[0].id).decision.decided_by, 'human:ben@shop.example');
    await until(() => vscode.commands.executeCommand<vscode.CodeLens[]>('vscode.executeCodeLensProvider', payments, 5),
      (found) => found.some((lens) => lens.command?.title === '4 decisions govern this file'), 'the code lens to pick up the new decision');
  });

  it('picks up changes made outside the editor', async () => {
    cli('propose', '--title', 'Made in the terminal', '--summary', 'S');
    await until(() => api.groups(), (groups) => groups.some((group) => group.items.some((item) => item.title === 'Made in the terminal')), 'the file watcher');
  });

  it('refuses a failing action without changing state', async () => {
    const before = api.groups().map((group) => group.items.length);
    assert.equal(await vscode.commands.executeCommand('decigraph.confirm', 'dec_ffffffff'), false);
    assert.deepEqual(api.groups().map((group) => group.items.length), before);
  });
});
