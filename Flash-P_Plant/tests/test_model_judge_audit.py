import json

import pytest

from model_judge_audit import prepare, save, verify, verify_parts


def test_blind_audit_preserves_mapped_endpoints_and_checks_fixed_queues(tmp_path):
    net = tmp_path
    (net / 'network').mkdir()
    (net / 'data').mkdir()
    save(net / 'data/curated_edges.json', {
        'edges': [{'eid':'E1','s':'ForeignA','t':'P','x':1},
                  {'eid':'E2','s':'B','t':'A','x':1}]
    })
    save(net / 'network/network.json', {
        'nodes':[{'id':'A','al':['ForeignA']},{'id':'P'}],
        'edges':[{'eid':'E1','s':'A','t':'P','x':1}]
    })
    save(net / 'data/evidence.json', {
        'edges':[{'eid':'E1','s':'ForeignA','t':'P','judgement':'partial'}],
        'perturbations':[{'id':'T1','quote':'hidden test evidence'}]
    })
    context = prepare(net)
    assert context['model_nodes'][0]['curated_edges'] == ['E1','E2']
    assert context['model_nodes'][0]['model_edges'] == ['E1']
    assert context['unused_edge_ids'] == ['E2']
    assert 'hidden test evidence' not in json.dumps(context)
    save(net / 'network/judge_node_audit.json', {'nodes':[
        {'node':'A','status':'concern','reason':'Review foreign transfer','edge_ids':['E1']},
        {'node':'P','status':'appropriate','reason':'Correct endpoint','edge_ids':['E1']}
    ]})
    save(net / 'network/judge_edge_audit.json', {'edges':[{'eid':'E2','status':'reconsider','reason':'Upstream input omitted'}]})
    assert verify_parts(net) == {'nodes':2,'unused_edges':1}
    save(net / 'network/judge_pathway_audit.json', {'pathways':[{'pathway':'Regulatory arm','status':'concern','reason':'Missing regulator','edge_ids':['E2']}]})
    save(net / 'network/judge_review_iteration_1.json', {'verdict':'iterate','suggestions':[{'type':'add_edge','priority':'medium','description':'Review upstream regulator','edge_ids':['E2']}]})
    assert verify(net) == {'nodes':2,'unused_edges':1,'pathways':1,'suggestions':1,'verdict':'iterate'}
    save(net / 'network/judge_edge_audit.json', {'edges':[]})
    with pytest.raises(ValueError, match='fixed review queue'):
        verify_parts(net)
    with pytest.raises(ValueError, match='fixed review queue'):
        verify(net)
