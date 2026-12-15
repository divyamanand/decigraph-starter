import networkx as nx
from decigraph.graph.lifecycle import plan_supersession


def plan(statuses, deps=(), supersedes=()):
    d = nx.DiGraph(); d.add_nodes_from(statuses); d.add_edges_from(deps)
    s = nx.DiGraph(); s.add_nodes_from(statuses); s.add_edges_from(supersedes)
    before = (set(d.edges), set(s.edges), statuses.copy())
    result = plan_supersession('old', 'new', statuses, d, s)
    assert before == (set(d.edges), set(s.edges), statuses)
    return result


def test_accepted_replacement():
    r = plan({'old':'accepted','new':'accepted','consumer':'accepted'}, [('consumer','old')])
    assert r.status_changes == {'old':'superseded'}
    assert r.relationship == {'source_id':'new','relation':'supersedes','target_id':'old'}
    assert not r.approval_required and not r.blockers
    assert r.dependency_revalidations == [{'decision_id':'consumer','old_target':'old','candidate_target':'new','automatic_rewire':False,'rewire_would_cycle':False}]


def test_proposal_is_conditional():
    r = plan({'old':'accepted','new':'proposed'})
    assert r.approval_required and not r.blockers
    assert r.status_changes == {'old':'superseded','new':'accepted'}


def test_terminal_replacement_and_old_are_blocked():
    r = plan({'old':'deprecated','new':'rejected'})
    assert len(r.blockers)==2 and not r.status_changes and r.relationship is None


def test_supersession_cycle_blocks_projection():
    r = plan({'old':'accepted','new':'accepted','mid':'superseded'}, supersedes=[('old','mid'),('mid','new')])
    assert 'cycle' in r.blockers[0] and not r.status_changes and r.relationship is None


def test_rewire_would_cycle_and_historical_consumer_excluded():
    statuses={'old':'accepted','new':'accepted','consumer':'accepted','historic':'deprecated','other':'proposed'}
    r=plan(statuses,[('consumer','old'),('new','consumer'),('historic','old'),('other','new')])
    assert r.replacement_upstream == ['consumer','old'] and r.replacement_downstream == ['other']
    assert len(r.dependency_revalidations)==1 and r.dependency_revalidations[0]['rewire_would_cycle']
    assert any('Replacement depends' in note for note in r.notes)


def test_self_rewire_not_allowed():
    r=plan({'old':'accepted','new':'accepted'},[('new','old')])
    assert r.dependency_revalidations[0]['rewire_would_cycle']
