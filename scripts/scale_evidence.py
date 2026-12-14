"""Measure the unchanged scale tests on both revisions; reject unhealthy CLI runs."""
import functools
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from types import SimpleNamespace


def check_read(command, completed, expected_count):
    """The scale fixture is clean: every measured read must complete successfully."""
    name = command[0]
    out, err = completed.stdout, completed.stderr
    if completed.returncode != 0 or err.strip() or 'Traceback (most recent call last)' in out:
        raise AssertionError(f'{name}: exit={completed.returncode}; stdout={out[-2000:]!r}; stderr={err[-2000:]!r}')
    if name == 'verify':
        valid = f'verify: ok: {expected_count} of {expected_count} decisions verified' in out and '0 errors, 0 warnings' in out
    elif name == 'validate':
        valid = bool(re.search(r'(?m)^0 errors,', out))
    elif name == 'review':
        valid = '**Passed**' in out and '0 errors, 0 conflicts, 0 warnings' in out and 'One more billing choice' in out
    elif name == 'status':
        match = re.search(r'(?m)^Decisions: (.*)$', out)
        valid = bool(match and sum(map(int, re.findall(r'(\d+) (?:accepted|proposed)', match[1]))) == expected_count)
    elif name in ('list', 'search'):
        valid = 'One more billing choice' in out and bool(re.search(r'(?m)^dec_[0-9a-f]+\s+(?:accepted|proposed)\s+Decision \d+', out))
    elif name == 'why':
        valid = 'src/app.py' in out and 'Decisions covering this file:' in out and 'none' in out
    elif name == 'hook':
        try:
            payload = json.loads(out)['hookSpecificOutput']
            valid = (payload['hookEventName'] == 'PreToolUse' and 'src/billing/mod4/x.py' in payload['additionalContext']
                     and 'Decision 32 about billing module 4' in payload['additionalContext'])
        except (ValueError, KeyError, TypeError):
            valid = False
    else:
        raise AssertionError(f'Unknown measured command: {command}')
    if not valid:
        raise AssertionError(f'{name}: missing fixture-specific result; stdout={out[-2000:]!r}')


def checked_timed(src):
    def timed(command, cwd, stdin=None):
        # Fixture size and result checks are deliberately outside the timed region.
        count = sum(1 for _ in (cwd / '.decisions' / 'decisions').glob('dec_*.md'))
        env = {**os.environ, 'PYTHONPATH': src}
        start = time.perf_counter()
        completed = subprocess.run([sys.executable, '-m', 'decigraph', *command], cwd=cwd,
                                   env=env, input=stdin, capture_output=True, text=True, timeout=120)
        elapsed = time.perf_counter() - start
        check_read(command, completed, count)
        print('SCALE_COMMAND ' + json.dumps({'command': command, 'exit': completed.returncode,
              'stdout_sha256': hashlib.sha256(completed.stdout.encode()).hexdigest(),
              'stdout_chars': len(completed.stdout), 'stderr_chars': len(completed.stderr),
              'elapsed_seconds': elapsed}))
        return elapsed
    return timed


def checked_status_run(args, **kwargs):
    """The supplemental fixture ignores warm-up failures and accepts exit 1."""
    result = subprocess.run(args, **kwargs)
    if args[1:3] == ['-m', 'decigraph']:
        name = args[3]
        expected = {'status': '5000 proposed', 'list': 'proposed', 'search': 'about billing handling',
                    'why': 'src/billing/mod4/x.py', 'validate': '5000 of 5000 decisions verified'}[name]
        out = result.stdout
        marker = expected.encode() if isinstance(out, bytes) else expected
        if result.returncode or result.stderr or not out or marker not in out:
            raise AssertionError(f'{name}: unhealthy supplemental read, exit={result.returncode}, '
                                 f'stderr={result.stderr!r}')
    return result


def pytest_collection_modifyitems(items):
    modules = {item.module for item in items}
    for module in modules:
        if module.__name__ == 'test_status_scale':
            # Intercept only this fixture's subprocess calls on both revisions.
            module.subprocess = SimpleNamespace(run=checked_status_run)
        if module.__name__ != 'test_scale':
            continue
        module.timed = checked_timed(module.SRC)
        for name in ('measure', 'write_timings'):
            original = getattr(module, name)

            def wrap(func, label):
                @functools.wraps(func)
                def measured(*args, **kwargs):
                    result = func(*args, **kwargs)
                    print('SCALE_EVIDENCE ' + json.dumps({'operation': label, 'seconds': result}, sort_keys=True))
                    return result
                return measured

            setattr(module, name, wrap(original, name))
