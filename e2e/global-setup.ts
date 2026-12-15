import { execFileSync } from 'node:child_process';
import { mkdtempSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';

// Builds the demo repositories in a temp folder and exports the graph pages the tests open.
export default function globalSetup() {
  const root = path.resolve(__dirname, '..');
  const python = process.env.DECIGRAPH_PYTHON || path.join(root, '.venv', 'bin', 'python');
  const work = mkdtempSync(path.join(tmpdir(), 'decigraph-e2e-'));
  const env = { ...process.env, DECIGRAPH_ACTOR: 'human:ben@shop.example' };
  delete env.CLAUDECODE;
  const run = (args: string[], cwd?: string) => execFileSync(python, args, { cwd, env, encoding: 'utf8' });
  run([path.join(root, 'demo', 'build_demo.py'), work]);
  const shop = path.join(work, 'shop-api');
  run(['-m', 'decigraph', 'export', 'html', '-o', path.join(work, 'main.html'), '--root', shop]);
  const graph = JSON.parse(run(['-m', 'decigraph', 'export', 'json', '--root', shop]));
  const subject = graph.nodes.find((node: { title: string }) => node.title === 'Use PostgreSQL for orders and payments');
  run(['-m', 'decigraph', 'export', 'html', '--impact', subject.id, '-o', path.join(work, 'impact.html'), '--root', shop]);
  execFileSync('git', ['-C', shop, 'checkout', '-q', 'feature/carts-in-redis']);
  run(['-m', 'decigraph', 'export', 'html', '-o', path.join(work, 'branch.html'), '--root', shop]);
  execFileSync('git', ['-C', shop, 'checkout', '-q', 'main']);
  const empty = path.join(work, 'empty');
  execFileSync('git', ['init', '-q', empty]);
  run(['-m', 'decigraph', 'init', '--root', empty]);
  run(['-m', 'decigraph', 'export', 'html', '-o', path.join(work, 'empty.html'), '--root', empty]);
  writeFileSync(path.join(__dirname, '.pages.json'), JSON.stringify({ work }));
}
