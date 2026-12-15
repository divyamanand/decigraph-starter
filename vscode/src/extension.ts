import * as crypto from 'node:crypto';
import * as fs from 'node:fs';
import * as path from 'node:path';
import * as vscode from 'vscode';
import { Cli, CliMissingError } from './cli';
import { GraphRequests } from './graphRequests';
import {
  Brief, FileTrace, Group, StatusPayload, codeLensTitle, contextValue, hoverMarkdown, lineAnnotation,
  insideRoot, person, segmentAt, statusBarText, statusLabel, treeGroups,
} from './model';

const DIRECTORY = '.decisions';

type GraphMessage = { type?: string; id?: string; path?: string; action?: string };

type TreeNode = { kind: 'group'; group: Group } | { kind: 'decision'; decision: Brief; waiting: boolean };

export interface Api {
  root(): string | undefined;
  trace(uri: vscode.Uri): Promise<FileTrace | undefined>;
  groups(): Group[];
  status(): StatusPayload | undefined;
  refresh(): Promise<void>;
  graphOpen(): boolean;
  graphMessages(): unknown[];
  graphResponse(): unknown;
  graphMessage(message: GraphMessage): Promise<void>;
  annotation(uri: vscode.Uri, line: number): Promise<string | undefined>;
}

export async function activate(context: vscode.ExtensionContext): Promise<Api> {
  const folder = (vscode.workspace.workspaceFolders ?? []).find((item) => fs.existsSync(path.join(item.uri.fsPath, DIRECTORY)));
  const root = folder?.uri.fsPath;
  const output = vscode.window.createOutputChannel('DeciGraph');
  context.subscriptions.push(output);
  await vscode.commands.executeCommand('setContext', 'decigraph.active', Boolean(root));

  const setting = <T>(name: string, fallback: T): T => vscode.workspace.getConfiguration('decigraph').get<T>(name, fallback);
  const cli = new Cli(root ?? '', () => setting('command', 'decigraph'));
  const traces = new Map<string, Promise<FileTrace | undefined>>();
  let status: StatusPayload | undefined;
  let everything: Brief[] = [];
  let warnedMissing = false;

  function report(error: unknown, loud: boolean): void {
    const message = error instanceof Error ? error.message : String(error);
    output.appendLine(new Date().toISOString() + '  ' + message);
    if (error instanceof CliMissingError) {
      if (warnedMissing) { return; }
      warnedMissing = true;
      void vscode.window.showErrorMessage(message, 'Open Settings').then((choice) => {
        if (choice) { void vscode.commands.executeCommand('workbench.action.openSettings', 'decigraph.command'); }
      });
    } else if (loud) {
      void vscode.window.showErrorMessage('DeciGraph: ' + message);
    }
  }

  function relative(uri: vscode.Uri): string | undefined {
    if (!root || uri.scheme !== 'file') { return undefined; }
    const rel = path.relative(root, uri.fsPath);
    if (rel.startsWith('..') || path.isAbsolute(rel) || rel.split(path.sep)[0] === DIRECTORY || rel.split(path.sep)[0] === '.git') { return undefined; }
    return rel.split(path.sep).join('/');
  }

  function trace(uri: vscode.Uri): Promise<FileTrace | undefined> {
    const rel = relative(uri);
    if (!rel) { return Promise.resolve(undefined); }
    let pending = traces.get(uri.fsPath);
    if (!pending) {
      pending = cli.run<FileTrace>(['why', rel]).catch((error) => { report(error, false); return undefined; });
      traces.set(uri.fsPath, pending);
    }
    return pending;
  }

  // ------------------------------------------------------------ code lens and hover
  const lensChanged = new vscode.EventEmitter<void>();
  const selector: vscode.DocumentSelector = { scheme: 'file' };
  context.subscriptions.push(lensChanged, vscode.languages.registerCodeLensProvider(selector, {
    onDidChangeCodeLenses: lensChanged.event,
    async provideCodeLenses(document) {
      if (!setting('codeLens', true)) { return []; }
      const title = codeLensTitle(await trace(document.uri));
      if (!title) { return []; }
      return [new vscode.CodeLens(new vscode.Range(0, 0, 0, 0), { title, command: 'decigraph.fileDecisions', arguments: [document.uri] })];
    },
  }));
  context.subscriptions.push(vscode.languages.registerHoverProvider(selector, {
    async provideHover(document, position) {
      if (document.isDirty) { return undefined; }   // line numbers no longer match the committed file
      const text = hoverMarkdown(await trace(document.uri), position.line + 1);
      if (!text) { return undefined; }
      const markdown = new vscode.MarkdownString(text);
      markdown.isTrusted = { enabledCommands: ['decigraph.showDecision', 'decigraph.openRecord'] };
      return new vscode.Hover(markdown);
    },
  }));

  // ------------------------------------------------------------------ decorations
  const lineNote = vscode.window.createTextEditorDecorationType({
    after: { margin: '0 0 0 3em', color: new vscode.ThemeColor('editorCodeLens.foreground'), fontStyle: 'italic' },
    rangeBehavior: vscode.DecorationRangeBehavior.ClosedOpen,
  });
  const marker = vscode.window.createTextEditorDecorationType({
    isWholeLine: true, borderWidth: '0 0 0 2px', borderStyle: 'solid',
    borderColor: new vscode.ThemeColor('editorInfo.foreground'),
    overviewRulerColor: new vscode.ThemeColor('editorInfo.foreground'), overviewRulerLane: vscode.OverviewRulerLane.Left,
  });
  context.subscriptions.push(lineNote, marker);

  async function decorate(editor: vscode.TextEditor | undefined): Promise<void> {
    if (!editor) { return; }
    const found = editor.document.isDirty ? undefined : await trace(editor.document.uri);
    if (editor !== vscode.window.activeTextEditor && !vscode.window.visibleTextEditors.includes(editor)) { return; }
    const markers = found && setting('lineMarkers', true)
      ? found.segments.filter((segment) => segment.decisions.length > 0)
        .map((segment) => new vscode.Range(segment.start - 1, 0, Math.min(segment.end, editor.document.lineCount) - 1, 0))
      : [];
    editor.setDecorations(marker, markers);
    const line = editor.selection.active.line;
    const note = setting('currentLineAnnotation', true) ? lineAnnotation(found, line + 1) : undefined;
    const end = editor.document.lineAt(Math.min(line, editor.document.lineCount - 1)).range.end;
    editor.setDecorations(lineNote, note ? [{ range: new vscode.Range(end, end), renderOptions: { after: { contentText: note } } }] : []);
  }

  // ------------------------------------------------------------------------- tree
  const treeChanged = new vscode.EventEmitter<void>();
  const waitingIds = () => new Set((status?.awaiting_your_approval ?? []).map((decision) => decision.id));
  const tree: vscode.TreeDataProvider<TreeNode> = {
    onDidChangeTreeData: treeChanged.event,
    getChildren(node) {
      if (!node) { return treeGroups(status, everything).map((group) => ({ kind: 'group', group }) as TreeNode); }
      if (node.kind !== 'group') { return []; }
      const waiting = waitingIds();
      return node.group.items.map((decision) => ({ kind: 'decision', decision, waiting: waiting.has(decision.id) }) as TreeNode);
    },
    getTreeItem(node) {
      if (node.kind === 'group') {
        const item = new vscode.TreeItem(node.group.label + ' (' + node.group.items.length + ')',
          node.group.expanded ? vscode.TreeItemCollapsibleState.Expanded : vscode.TreeItemCollapsibleState.Collapsed);
        item.contextValue = 'group';
        return item;
      }
      const decision = node.decision;
      const item = new vscode.TreeItem(decision.title, vscode.TreeItemCollapsibleState.None);
      item.id = node.waiting + ':' + decision.id + ':' + decision.status;
      item.description = statusLabel(decision) + ' · ' + person(decision.decided_by ?? decision.proposed_by);
      // Plain text: decision text is untrusted and must not be rendered as Markdown here.
      item.tooltip = decision.title + '\n\n' + decision.summary
        + (decision.paths.length ? '\n\nGoverns: ' + decision.paths.join(', ') : '');
      item.contextValue = contextValue(decision, node.waiting);
      item.iconPath = new vscode.ThemeIcon(decision.needs_human_confirmation ? 'hubot'
        : ({ accepted: 'pass', proposed: 'question', rejected: 'error', deprecated: 'circle-slash', superseded: 'history' } as Record<string, string>)[decision.status] ?? 'circle-outline');
      item.command = { command: 'decigraph.showDecision', title: 'Show Decision', arguments: [decision.id] };
      return item;
    },
  };
  context.subscriptions.push(treeChanged, vscode.window.registerTreeDataProvider('decigraph.decisions', tree));

  const bar = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Left, 5);
  bar.command = 'decigraph.decisions.focus';
  context.subscriptions.push(bar);

  // ------------------------------------------------------------------ graph panel
  let panel: vscode.WebviewPanel | undefined;
  let pendingSelection: string | undefined;
  let graphRequests: GraphRequests | undefined;
  const graphMessages: unknown[] = [];
  let graphResponse: unknown;

  async function sendGraphData(): Promise<void> { await graphRequests?.refresh(); }

  async function receiveGraphMessage(message: GraphMessage): Promise<void> {
    graphMessages.push(message);
    if (message.type === 'ready') { await sendGraphData(); }
    if (message.type === 'impact' && message.id && /^dec_[0-9a-f]{32}$/.test(message.id)) {
      await graphRequests?.select(message.id);
    }
    if (message.type === 'clearImpact') { await graphRequests?.select(); }
    if (message.type === 'openDecision' && message.id) { void vscode.commands.executeCommand('decigraph.openRecord', message.id); }
    if (message.type === 'openPath' && message.path && root) { void openPath(message.path); }
    if (message.type === 'action' && message.id && ['accept', 'reject', 'confirm'].includes(message.action ?? '')) {
      void vscode.commands.executeCommand('decigraph.' + message.action, message.id);
    }
  }

  function showGraph(select?: string): void {
    pendingSelection = select;
    if (panel) {
      panel.reveal();
      if (select) { void panel.webview.postMessage({ type: 'select', id: select }); pendingSelection = undefined; }
      return;
    }
    panel = vscode.window.createWebviewPanel('decigraph.graph', 'Decision Graph', vscode.ViewColumn.Active,
      { enableScripts: true, retainContextWhenHidden: true });
    const nonce = crypto.randomBytes(16).toString('base64');
    const policy = "default-src 'none'; style-src 'unsafe-inline'; script-src 'nonce-" + nonce + "'; img-src data:";
    const page = fs.readFileSync(path.join(context.extensionPath, 'media', 'graph.html'), 'utf8')
      .replace('<meta charset="utf-8">', '<meta charset="utf-8">\n<meta http-equiv="Content-Security-Policy" content="' + policy + '">')
      .split('<script>').join('<script nonce="' + nonce + '">');
    panel.webview.html = page;
    const current = panel;
    graphRequests = new GraphRequests((args) => cli.run<unknown>(args), (message) => {
      if (panel !== current) return;
      graphResponse = message;
      void current.webview.postMessage(message);
      if (message.type === 'data' && pendingSelection) {
        void current.webview.postMessage({ type: 'select', id: pendingSelection });
        pendingSelection = undefined;
      }
    }, (error) => report(error, true));
    panel.onDidDispose(() => {
      if (panel !== current) return;
      graphRequests?.dispose(); graphRequests = undefined; panel = undefined; graphResponse = undefined;
    }, undefined, context.subscriptions);
    panel.webview.onDidReceiveMessage((message: GraphMessage) => {
      if (panel === current) void receiveGraphMessage(message);
    }, undefined, context.subscriptions);
  }

  async function openPath(target: string): Promise<void> {
    // Scope paths come from decision records, which anyone with write access can author.
    const safe = insideRoot(target, path.sep);
    if (!safe) { void vscode.window.showWarningMessage('"' + target + '" is not a path inside this repository.'); return; }
    const full = path.join(root!, safe);
    if (!fs.existsSync(full)) { void vscode.window.showWarningMessage('"' + target + '" does not exist in this checkout.'); return; }
    if (fs.statSync(full).isDirectory()) { await vscode.commands.executeCommand('revealInExplorer', vscode.Uri.file(full)); }
    else { await vscode.window.showTextDocument(vscode.Uri.file(full)); }
  }

  // -------------------------------------------------------------------- refreshing
  async function refresh(): Promise<void> {
    if (!root) { return; }
    traces.clear();
    try {
      [status, everything] = await Promise.all([
        cli.run<StatusPayload>(['status']),
        cli.run<{ decisions: Brief[] }>(['list', '--limit', '1000']).then((result) => result.decisions),
      ]);
    } catch (error) { report(error, false); }
    bar.text = statusBarText(status);
    bar.tooltip = status ? 'DeciGraph — you are ' + (status.you ?? 'not identified (set git user.email)')
      + (status.problems.length ? '\n' + status.problems.length + ' problem(s) to check' : '') : 'DeciGraph';
    bar.show();
    treeChanged.fire();
    lensChanged.fire();
    await Promise.all(vscode.window.visibleTextEditors.map(decorate));
    await sendGraphData();
  }

  let timer: NodeJS.Timeout | undefined;
  const refreshSoon = () => { if (timer) { clearTimeout(timer); } timer = setTimeout(() => { void refresh(); }, 300); };
  if (root) {
    for (const pattern of [DIRECTORY + '/decisions/*.md', DIRECTORY + '/graph/edges/*.json', DIRECTORY + '/journal/*.json', DIRECTORY + '/config.yaml', '.git/logs/HEAD']) {
      const watcher = vscode.workspace.createFileSystemWatcher(new vscode.RelativePattern(root, pattern));
      watcher.onDidCreate(refreshSoon); watcher.onDidChange(refreshSoon); watcher.onDidDelete(refreshSoon);
      context.subscriptions.push(watcher);
    }
  }
  context.subscriptions.push(
    vscode.window.onDidChangeActiveTextEditor((editor) => { void decorate(editor); }),
    vscode.window.onDidChangeTextEditorSelection((event) => { void decorate(event.textEditor); }),
    vscode.workspace.onDidChangeTextDocument((event) => {
      const editor = vscode.window.visibleTextEditors.find((item) => item.document === event.document);
      if (editor) { void decorate(editor); }
    }),
    vscode.workspace.onDidSaveTextDocument((document) => {
      traces.delete(document.uri.fsPath);
      lensChanged.fire();
      void decorate(vscode.window.visibleTextEditors.find((item) => item.document === document));
    }),
    vscode.workspace.onDidChangeConfiguration((event) => { if (event.affectsConfiguration('decigraph')) { warnedMissing = false; void refresh(); } }),
  );

  // --------------------------------------------------------------------- commands
  const idOf = (argument: unknown): string | undefined => typeof argument === 'string' ? argument
    : (argument as TreeNode | undefined)?.kind === 'decision' ? (argument as { decision: Brief }).decision.id : undefined;
  const titleOf = (id: string) => everything.find((decision) => decision.id === id)?.title ?? id.slice(0, 12);

  async function act(args: string[], done: string): Promise<boolean> {
    try {
      const result = await cli.run<{ warnings: { message: string }[] }>(args);
      const warning = result.warnings?.[0]?.message;
      void vscode.window.showInformationMessage(done + (warning ? ' ' + warning : ''));
      await refresh();
      return true;
    } catch (error) { report(error, true); return false; }
  }

  async function pick(decisions: Brief[], placeHolder: string): Promise<void> {
    const choice = await vscode.window.showQuickPick(decisions.map((decision) => ({
      label: decision.title, description: statusLabel(decision), detail: decision.summary, id: decision.id,
    })), { placeHolder, matchOnDetail: true });
    if (choice) { showGraph(choice.id); }
  }

  const register = (name: string, handler: (...args: any[]) => unknown) =>
    context.subscriptions.push(vscode.commands.registerCommand(name, handler));

  register('decigraph.refresh', () => refresh());
  register('decigraph.showGraph', () => showGraph());
  register('decigraph.showDecision', (argument: unknown) => showGraph(idOf(argument)));
  register('decigraph.openRecord', async (argument: unknown) => {
    const id = idOf(argument);
    if (id && root) { await vscode.window.showTextDocument(vscode.Uri.file(path.join(root, DIRECTORY, 'decisions', id + '.md')), { preview: true }); }
  });
  register('decigraph.accept', async (argument: unknown) => {
    const id = idOf(argument);
    return id ? act(['accept', id], 'Recorded your approval of "' + titleOf(id) + '".') : false;
  });
  register('decigraph.confirm', async (argument: unknown) => {
    const id = idOf(argument);
    return id ? act(['confirm', id], 'Confirmed "' + titleOf(id) + '".') : false;
  });
  register('decigraph.reject', async (argument: unknown, givenReason?: string) => {
    const id = idOf(argument);
    if (!id) { return false; }
    const reason = givenReason ?? await vscode.window.showInputBox({
      prompt: 'Why is "' + titleOf(id) + '" rejected?', placeHolder: 'The reason is kept in the decision history',
      validateInput: (value) => value.trim() ? undefined : 'A reason is required',
    });
    return reason ? act(['reject', id, '--reason', reason], 'Rejected "' + titleOf(id) + '".') : false;
  });
  register('decigraph.fileDecisions', async (uri?: vscode.Uri) => {
    const target = uri ?? vscode.window.activeTextEditor?.document.uri;
    const found = target ? await trace(target) : undefined;
    if (!found?.file_decisions.length) { void vscode.window.showInformationMessage('No accepted decision covers this file.'); return; }
    await pick(found.file_decisions, 'Decisions governing ' + found.path);
  });
  register('decigraph.whyLine', async () => {
    const editor = vscode.window.activeTextEditor;
    if (!editor) { return; }
    if (editor.document.isDirty) { void vscode.window.showInformationMessage('Save the file first: line history is read from the saved file.'); return; }
    const found = await trace(editor.document.uri);
    const onLine = segmentAt(found, editor.selection.active.line + 1)?.decisions ?? [];
    const ids = new Set(onLine.map((decision) => decision.id));
    const all = [...onLine, ...(found?.file_decisions ?? []).filter((decision) => !ids.has(decision.id))];
    if (!all.length) { void vscode.window.showInformationMessage('No decision is recorded for this line or this file.'); return; }
    await pick(all, onLine.length ? 'Decisions behind line ' + (editor.selection.active.line + 1) : 'No decision on this line; these cover the file');
  });
  register('decigraph.propose', async (preset?: { title: string; summary: string; path?: string }) => {
    const title = preset?.title ?? await vscode.window.showInputBox({ prompt: 'What was decided? (a few words)', placeHolder: 'Use PostgreSQL for orders',
      validateInput: (value) => value.trim().length >= 3 ? undefined : 'At least three characters' });
    if (!title) { return false; }
    const summary = preset?.summary ?? await vscode.window.showInputBox({ prompt: 'One or two sentences stating the decision',
      validateInput: (value) => value.trim() ? undefined : 'A summary is required' });
    if (!summary) { return false; }
    let governed = preset?.path;
    const active = vscode.window.activeTextEditor ? relative(vscode.window.activeTextEditor.document.uri) : undefined;
    if (!preset && active) {
      const folderPath = path.posix.dirname(active);
      const choice = await vscode.window.showQuickPick([
        { label: active, description: 'this file' },
        ...(folderPath !== '.' ? [{ label: folderPath, description: 'its folder' }] : []),
        { label: '', description: 'no specific path' },
      ], { placeHolder: 'Which code does this decision govern?' });
      if (!choice) { return false; }
      governed = choice.label || undefined;
    }
    return act(['propose', '--title', title, '--summary', summary, ...(governed ? ['--path', governed] : [])], 'Proposed "' + title + '".');
  });

  if (root) { await refresh(); }

  return {
    root: () => root,
    trace,
    groups: () => treeGroups(status, everything),
    status: () => status,
    refresh,
    graphOpen: () => Boolean(panel),
    graphMessages: () => graphMessages,
    graphResponse: () => graphResponse,
    graphMessage: receiveGraphMessage,
    annotation: async (uri, line) => lineAnnotation(await trace(uri), line),
  };
}

export function deactivate(): void {}
