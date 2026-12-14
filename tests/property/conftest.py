"""Profiles for generated tests; no global health-check suppression."""
import os
from hypothesis import settings

settings.register_profile("dev", max_examples=40, stateful_step_count=15, deadline=None)
settings.register_profile("ci", max_examples=80, stateful_step_count=20,
                          deadline=None, derandomize=True, print_blob=True)
settings.register_profile("deep", max_examples=500, stateful_step_count=50,
                          deadline=None, print_blob=True)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "ci" if os.environ.get("CI") else "dev"))
