"""Prove failure shrinking and replay in an isolated synthetic negative control.

The intentional failure is outside the product suite; the experiment itself
succeeds only if all three subprocesses reproduce the same minimized failure.
"""
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

SOURCE = '''from hypothesis import given, settings, strategies as st, reproduce_failure

@settings(max_examples=50, database=None, deadline=None, print_blob=True)
@given(n=st.integers(min_value=0, max_value=100))
def test_mutant(n):
    # Deliberately incorrect boundary: the smallest counterexample is 7.
    assert n < 7
'''

def execute(path, *args):
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", str(path), *args],
        cwd=path.parent, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, timeout=60,
    )
    print(result.stdout)
    if result.returncode != 1 or not re.search(r"\bn\s*=\s*7\b", result.stdout):
        raise RuntimeError("expected one minimized assertion failure at n=7")
    if "1 failed" not in result.stdout or "ERROR collecting" in result.stdout:
        raise RuntimeError("unexpected pytest result")
    return result.stdout

def main():
    with TemporaryDirectory() as temp:
        path = Path(temp) / "test_mutant.py"
        path.write_text(SOURCE, encoding="utf-8")
        first = execute(path, "--hypothesis-seed=42")
        second = execute(path, "--hypothesis-seed=42")
        pattern = r"@reproduce_failure\(['\"][^'\"]+['\"],\s*b['\"][A-Za-z0-9+/=]+['\"]\)"
        one, two = re.search(pattern, first), re.search(pattern, second)
        if not one or not two or one.group() != two.group():
            raise RuntimeError("same fixed seed did not produce the same reproduction blob")
        path.write_text(SOURCE.replace("@settings", one.group()+"\n@settings", 1), encoding="utf-8")
        execute(path)
        print("PASS: shrinking, fixed-seed replay and exact versioned blob replay all reproduced n=7")

if __name__ == "__main__":
    main()
