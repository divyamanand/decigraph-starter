"""Negative controls for the acceptance plugin used on baseline and candidate."""
import importlib.util
import json
from pathlib import Path
from subprocess import CompletedProcess

import pytest


def load(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parents[1] / 'scripts' / f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


scale = load('scale_evidence')
summary = load('summarize_scale')


@pytest.mark.parametrize('name', sorted(summary.EXPECTED['measure']))
def test_crashed_or_empty_reads_are_not_measurements(name):
    for result in (CompletedProcess([], 1, '', 'Traceback (most recent call last): RuntimeError'),
                   CompletedProcess([], 0, '', '')):
        with pytest.raises(AssertionError):
            scale.check_read([name], result, 5001)


def test_complete_evidence_and_reject_empty_duplicate_metrics(tmp_path):
    rows = [{'operation': op, 'seconds': dict.fromkeys(keys, 1.)} for op, keys in summary.EXPECTED.items()]
    commands = [{'command': [name], 'exit': 0, 'stdout_chars': 5, 'stderr_chars': 0, 'stdout_sha256': '0' * 64, 'elapsed_seconds': 1.}
                for name in summary.EXPECTED['measure'] for _ in range(2)]
    def write(prefix, evidence):
        prefix.with_suffix('.log').write_text('\n'.join(['SCALE_COMMAND ' + json.dumps(c) for c in commands] +
                                                      ['SCALE_EVIDENCE ' + json.dumps(e) for e in evidence]))
        prefix.with_suffix('.rss-kib').write_text('100\n')
    for revision in ('baseline', 'candidate'):
        for iteration in range(1, 4):
            write(tmp_path / f'{revision}-scale-{iteration}', rows)
    assert not any(v['missing'] for v in summary.summarize(tmp_path).values())
    prefix = tmp_path / 'candidate-scale-1'
    write(prefix, rows[1:])
    failed = summary.summarize(tmp_path)['candidate']
    assert failed['missing']
    assert failed['metrics']['warm.why']['samples'] == [1., 1., 1.]
    assert failed['metrics']['cold.why']['samples'] == [1., 1., 1.]
    for invalid in (-1, float('nan'), 2.):
        commands[-1]['elapsed_seconds'] = invalid
        write(prefix, rows)
        assert summary.summarize(tmp_path)['candidate']['missing']
    commands[-1]['elapsed_seconds'] = 1.
    for broken in ([{'operation': 'measure', 'seconds': {}}, rows[1]], [*rows, rows[0]],
                   [{'operation': 'measure', 'seconds': dict.fromkeys(summary.EXPECTED['measure'], float('nan'))}, rows[1]]):
        write(prefix, broken)
        assert summary.summarize(tmp_path)['candidate']['missing']


def test_direct_scale_runner_rejects_crashed_cli(tmp_path, monkeypatch):
    # Direct invocation (without the comparison plugin) must fail closed too.
    import test_scale
    (tmp_path / 'decigraph.py').write_text('raise RuntimeError("crash before doing work")', encoding='utf-8')
    monkeypatch.setattr(test_scale, 'SRC', str(tmp_path))
    with pytest.raises(AssertionError, match='crash before doing work'):
        test_scale.measure(tmp_path, dict.fromkeys(summary.EXPECTED['measure'], 100), cold_budget=100)


@pytest.mark.parametrize('output', ['5000 proposed', b'5000 proposed'])
def test_supplemental_status_checks_both_warmup_and_measured_calls(monkeypatch, output):
    args = ['python', '-m', 'decigraph', 'status']
    result = CompletedProcess(args, 0, output, '')
    monkeypatch.setattr(scale.subprocess, 'run', lambda args: result)
    assert scale.checked_status_run(args) is result
    result.returncode = 1
    with pytest.raises(AssertionError):
        scale.checked_status_run(args)
    result.returncode = 0
    result.stdout = 'wrong fixture'
    with pytest.raises(AssertionError):
        scale.checked_status_run(args)
