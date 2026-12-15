"""Offline negative controls for Linux benchmark qualification. No timing assumptions."""
import json

import pytest

from test_scale_evidence import load

host = load("benchmark_host")


@pytest.mark.parametrize("suite", ["scale", "supplemental"])
def test_qualification_is_separate_and_fail_closed(tmp_path, suite):
    paired = suite == "scale"
    for revision in ("baseline", "candidate"):
        for suffix in (["scale-1", "scale-2", "scale-3"] if paired else ["supplemental"]):
            prefix = tmp_path / f"{revision}-{suffix}"
            data = {"environment": {"packages_sha256": "same"}, "before": {"epoch": 1}, "exit": 0}
            prefix.with_suffix(".host.json").write_text(json.dumps(data))
            prefix.with_suffix(".xml").write_text("<testsuite>" + "<testcase/>" * (2 if paired else 4) + "</testsuite>")
            prefix.with_suffix(".rss-kib").write_text("100")
    assert host.report(tmp_path, suite)["comparison_qualified"]
    data["environment"]["packages_sha256"] = "different"
    prefix.with_suffix(".host.json").write_text(json.dumps(data))
    assert not host.report(tmp_path, suite)["comparison_qualified"]
    data["environment"]["packages_sha256"] = "same"
    data["exit"] = 1
    baseline = tmp_path / prefix.name.replace("candidate", "baseline")
    baseline.with_suffix(".host.json").write_text(json.dumps(data))
    result = host.report(tmp_path, suite)
    assert not result["baseline_qualified"] and result["candidate_absolute_pass"] and not result["comparison_qualified"]
    prefix.with_suffix(".xml").write_text("<testsuite><testcase><skipped/></testcase></testsuite>")
    assert not host.report(tmp_path, suite)["candidate_absolute_pass"]


def test_child_failure_survives_diagnostics(tmp_path, monkeypatch):
    from subprocess import CompletedProcess
    monkeypatch.setattr(host, "environment", lambda: {})
    monkeypatch.setattr(host, "snapshot", lambda: {})
    monkeypatch.setattr(host.subprocess, "run", lambda args: CompletedProcess(args, 2))
    assert host.run(tmp_path / "sample", ["-m", "scale"]) == 2
    assert json.loads((tmp_path / "sample.host.json").read_text())["exit"] == 2
