"""Pytest plugin: report the unmodified end-to-end benchmark's measurements."""
import functools
import json


def pytest_collection_modifyitems(items):
    modules = {item.module for item in items}
    for module in modules:
        if module.__name__ != "test_scale":
            continue
        for name in ("measure", "write_timings"):
            original = getattr(module, name)

            def wrap(func, label):
                @functools.wraps(func)
                def measured(*args, **kwargs):
                    result = func(*args, **kwargs)
                    print("SCALE_EVIDENCE " + json.dumps({"operation": label, "seconds": result}, sort_keys=True))
                    return result
                return measured

            setattr(module, name, wrap(original, name))
