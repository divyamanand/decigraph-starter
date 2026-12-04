import pytest

from decigraph.service.errors import InvalidConfig
from decigraph.service.policy import DecisionPolicy


def load(tmp_path, text):
    (tmp_path / "config.yaml").write_text(text, encoding="utf-8")
    return DecisionPolicy.load(tmp_path)


def test_defaults_are_inert(tmp_path):
    for policy in (DecisionPolicy(), DecisionPolicy.load(tmp_path)):
        assert policy.verify_approvals is False
        assert policy.identities == {}
        assert policy.github_login("a@b.com") is None
        assert policy.unmapped_emails(["a@b.com"]) == ["a@b.com"]


def test_loads_values_and_lowercases_emails(tmp_path):
    policy = load(tmp_path, "verify_approvals: true\nidentities:\n  Dev.One@Example.COM: Dev-One\n")
    assert policy.verify_approvals is True
    assert policy.identities == {"dev.one@example.com": "Dev-One"}
    assert policy.github_login("DEV.one@example.com ") == "Dev-One"
    assert policy.github_login("other@example.com") is None


def test_unmapped_emails_are_listed_once_sorted_and_normalised(tmp_path):
    policy = load(tmp_path, "identities:\n  a@x.io: alice\n")
    assert policy.unmapped_emails(["B@x.io", "A@x.io", "b@x.io", "c@x.io"]) == ["b@x.io", "c@x.io"]
    assert policy.unmapped_emails([]) == []


@pytest.mark.parametrize("text", [
    "verify_approvals: yes please\n",
    "verify_approvals: 1\n",
    "identities: [a@x.io]\n",
    "identities: alice\n",
    "identities:\n  a@x.io: 123\n",
    "identities:\n  a@x.io: [alice]\n",
    "identities:\n  a@x.io: ''\n",
    "identities:\n  a@x.io: -alice\n",
    "identities:\n  a@x.io: alice-\n",
    "identities:\n  a@x.io: al--ice\n",
    "identities:\n  a@x.io: al_ice\n",
    "identities:\n  a@x.io: 'al ice'\n",
    "identities:\n  a@x.io: '@alice'\n",
    "identities:\n  a@x.io: %s\n" % ("a" * 40),
    "identities:\n  not-an-email: alice\n",
    "identities:\n  '': alice\n",
    "identities:\n  a@x.io: alice\n  A@X.io: bob\n",
])
def test_invalid_values_are_rejected(tmp_path, text):
    with pytest.raises(InvalidConfig, match="Invalid settings in"):
        load(tmp_path, text)


def test_duplicate_email_with_same_login_is_fine(tmp_path):
    policy = load(tmp_path, "identities:\n  a@x.io: alice\n  A@x.io: alice\n")
    assert policy.identities == {"a@x.io": "alice"}


def test_init_template_has_commented_keys(tmp_path):
    from decigraph.cli import _CONFIG_TEMPLATE
    text = _CONFIG_TEMPLATE.format(allow_agent_accept="true", required_approvals=1)
    assert "# verify_approvals: false" in text and "# identities:" in text
    policy = load(tmp_path, text)
    assert policy.verify_approvals is False and policy.identities == {}
