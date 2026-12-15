"""Require complete per-operation evidence before reporting paired timing statistics."""
import json
import math
from pathlib import Path
from statistics import median
import sys

EXPECTED = {
    'measure': {'hook', 'list', 'review', 'search', 'status', 'validate', 'verify', 'why'},
    'write_timings': {'accept', 'comment', 'first (cold indexes)', 'propose'},
}


def summarize(root: Path) -> dict:
    summary = {}
    for revision in ('baseline', 'candidate'):
        samples, missing = {}, []
        for iteration in range(1, 4):
            prefix = root / f'{revision}-scale-{iteration}'
            records = {}
            commands = []
            log = prefix.with_suffix('.log')
            if log.exists():
                for line in log.read_text(encoding='utf-8').splitlines():
                    try:
                        if 'SCALE_COMMAND ' in line:
                            commands.append(json.loads(line.split('SCALE_COMMAND ', 1)[1]))
                        if 'SCALE_EVIDENCE ' not in line:
                            continue
                        evidence = json.loads(line.split('SCALE_EVIDENCE ', 1)[1])
                        operation, times = evidence['operation'], evidence['seconds']
                        if operation not in EXPECTED or operation in records or set(times) != EXPECTED[operation]:
                            raise ValueError('unexpected, duplicate or incomplete metric set')
                        if any(type(v) not in (int, float) or not math.isfinite(v) or v < 0 for v in times.values()):
                            raise ValueError('invalid timing')
                        records[operation] = times
                    except (TypeError, ValueError, KeyError, AttributeError) as exc:
                        missing.append(f'iteration {iteration}: invalid evidence ({exc})')
            if set(records) != set(EXPECTED):
                missing.append(f'iteration {iteration}: incomplete timings')
            for operation, times in records.items():
                for name, value in times.items():
                    samples.setdefault(f'{operation}.{name}', []).append(value)
            try:
                names = [row['command'][0] for row in commands]
                # Keep both samples even if the original test raised before
                # returning its measurements. Never fill in a missing operation.
                for row in commands:
                    elapsed = row['elapsed_seconds']
                    if type(elapsed) not in (float, int) or not math.isfinite(elapsed) or elapsed < 0:
                        raise ValueError('invalid command timing')
                if (sorted(names) != sorted(list(EXPECTED['measure']) * 2)
                        or any(row['exit'] != 0 or row['stdout_chars'] <= 0 or row['stderr_chars'] != 0
                               or len(row['stdout_sha256']) != 64 for row in commands)):
                    raise ValueError('expected two successful, nonempty results per read command')
                for index, row in enumerate(commands):
                    name = names[index]
                    phase = 'warm' if name in names[:index] else 'cold'
                    elapsed = row['elapsed_seconds']
                    samples.setdefault(f'{phase}.{name}', []).append(elapsed)
                    if phase == 'warm' and 'measure' in records and records['measure'][name] != elapsed:
                        raise ValueError(f'inconsistent timing for {name}')
            except (TypeError, ValueError, KeyError, IndexError) as exc:
                missing.append(f'iteration {iteration}: incomplete command health ({exc})')
            rss = prefix.with_suffix('.rss-kib')
            try:
                value = int(rss.read_text().strip())
                if value <= 0:
                    raise ValueError('RSS must be positive')
                samples.setdefault('peak_rss_kib', []).append(value)
            except (OSError, ValueError) as exc:
                missing.append(f'iteration {iteration}: invalid RSS ({exc})')
        summary[revision] = {
            'metrics': {name: {'median': median(values), 'worst': max(values), 'samples': values}
                        for name, values in sorted(samples.items())},
            'missing': missing,
        }
    return summary


if __name__ == '__main__':
    result = summarize(Path(sys.argv[1]))
    print(json.dumps(result, indent=2, sort_keys=True))
    sys.exit(int(any(row['missing'] for row in result.values())))
