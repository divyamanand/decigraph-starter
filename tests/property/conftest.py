"""Profiles for generated tests; no global health-check suppression."""
import os
from hypothesis import settings

settings.register_profile("dev", max_examples=40, stateful_step_count=15, deadline=None)
settings.register_profile("ci", max_examples=80, stateful_step_count=20,
                          deadline=None, derandomize=True, print_blob=True)
settings.register_profile("deep", max_examples=500, stateful_step_count=50,
                          deadline=None, print_blob=True)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "ci" if os.environ.get("CI") else "dev"))

def pytest_terminal_summary(terminalreporter):
    from .metrics import operations, sequences
    if not sequences:
        return
    terminalreporter.section("Stateful execution counts")
    for machine, count in sorted(sequences.items()):
        rows = {action: n for (name, action), n in operations.items() if name == machine}
        terminalreporter.write_line(f"{machine}: {count} completed sequences, {sum(rows.values())} rule invocations")
        terminalreporter.write_line(", ".join(f"{action}={n}" for action, n in sorted(rows.items())))
