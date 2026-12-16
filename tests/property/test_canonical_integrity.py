"""Canonical hash oracle and real checkout normalization without accepting edits."""
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import timedelta
from itertools import count
from hypothesis import given, strategies as st
from decigraph import Decision, DecisionService, review
from decigraph.integrity import content_hash
from decigraph.service import Actor
from conftest import git
from .strategies import T0, words

@given(st.lists(words,min_size=1,max_size=6),st.sampled_from(["\n","\r\n","\r"]),st.booleans())
def test_canonical_hash_matches_independent_digest(lines,separator,bom):
    expected="sha256:"+hashlib.sha256(("\n".join(lines)+"\n").encode()).hexdigest()
    actual=("\ufeff" if bom else "")+separator.join(lines)+separator
    assert content_hash(actual.encode())==expected
    assert content_hash(actual.replace(lines[0],lines[0]+"x",1).encode())!=expected

@given(st.booleans(),st.integers(0,2))
def test_checkout_newlines_are_not_tampering_but_content_edits_are(crlf,victim):
    with TemporaryDirectory() as tmp:
        root=Path(tmp)
        git(root,"init","-q","-b","main")
        git(root,"config","user.name","Author")
        git(root,"config","user.email","author@example.com")
        git(root,"config","commit.gpgsign","false")
        git(root,"config","core.autocrlf","true" if crlf else "false")
        ticks=count()
        svc=DecisionService(root,clock=lambda:T0+timedelta(seconds=next(ticks)))
        actor=Actor.human("author@example.com")
        (svc.base_dir/".gitignore").write_text("graph/index/\n.lock\n",encoding="utf-8")
        d=svc.propose(Decision(title="Record",summary="Original"),actor=actor).decisions[0]
        svc.accept(d.id,actor=actor)
        svc.comment(d.id,actor=actor,text="Initial comment")
        git(root,"add","-A")
        git(root,"commit","-qm","original")
        files=sorted(svc.journal.storage_dir.glob("*.json"))
        initial={p.name:p.read_bytes() for p in files}
        for p in files:
            p.unlink()
        git(root,"checkout","HEAD","--",".decisions/journal")
        for p in files:
            expected=initial[p.name]
            assert p.read_bytes()==(expected.replace(b"\n",b"\r\n") if crlf else expected)
        assert review.verify_worktree(root).ok
        target=files[victim]
        # Keep JSON valid, alter one event's actor name (no hash-normalization ambiguity).
        data=target.read_bytes()
        assert b'"name": null' in data
        target.write_bytes(data.replace(b'"name": null',b'"name": "forged"',1))
        issues=review.verify_worktree(root).issues
        assert any(i.code=="journal_event_edited" and i.level=="error" for i in issues)
