"""Two independently acyclic branches, a real Git union, and PR review."""
from datetime import timedelta
from itertools import count
from pathlib import Path
from tempfile import TemporaryDirectory
from hypothesis import given, strategies as st
from decigraph import Decision, DecisionService, review
from decigraph.service import Actor
from conftest import git
from .strategies import T0

@given(st.integers(2,5), st.data())
def test_individually_acyclic_branches_can_merge_into_detected_cycle(n,data):
    cut = data.draw(st.integers(1,n-1))
    with TemporaryDirectory() as temp:
        root=Path(temp)
        git(root,"init","-q","-b","main")
        git(root,"config","user.name","Asha")
        git(root,"config","user.email","asha@example.com")
        git(root,"config","commit.gpgsign","false")
        ticks=count()
        svc=DecisionService(root,clock=lambda:T0+timedelta(seconds=next(ticks)))
        actor=Actor.human("asha@example.com")
        ds=[svc.propose(Decision(title=f"Decision {i}",summary="S"),actor=actor).decisions[0].id for i in range(n)]
        (svc.base_dir/".gitignore").write_text("graph/index/\n.lock\n",encoding="utf-8")
        def commit(label):
            git(root,"add","-A")
            git(root,"commit","-q","-m",label)
        commit("base")
        pairs=list(zip(ds,ds[1:]+ds[:1]))
        for name,edges in (("left",pairs[:cut]),("right",pairs[cut:])):
            git(root,"checkout","-q","-b",name,"main")
            for a,b in edges:
                svc.link(a,"depends_on",b,actor=actor)
            commit(name)
            assert not any(f.code=="depends_on_cycle" for f in review.review(root,"main","HEAD").findings)
        git(root,"checkout","-q","left")
        git(root,"merge","-q","--no-edit","right")
        findings=[f for f in review.review(root,"main","HEAD").findings if f.code=="depends_on_cycle"]
        assert any(f.new and f.level=="error" and set(f.decision_ids)==set(ds) for f in findings)
