import pandas as pd

from phase2.select_tasks import allocate, select


def test_allocate_largest_remainder():
    assert allocate({"a": 19, "b": 31}, 40) == {"a": 15, "b": 25}
    assert allocate({"a": 1, "b": 1}, 1) == {"a": 1, "b": 0}
    assert allocate({"a": 3, "b": 2}, 9) == {"a": 3, "b": 2}


def _cands():
    rows = []
    for i in range(10):
        rows.append({"instance_id": f"t{i}", "group_id": "g1" if i < 6 else "g2",
                     "eligible": i != 9, "cal_resolved": i % 3 != 0})
    return pd.DataFrame(rows)


def test_select_prefers_resolved_and_skips_ineligible():
    out = select(_cands(), 7, seed=1)
    sel = out[out.selected]
    assert len(sel) == 7
    assert not sel.instance_id.eq("t9").any()                 # ineligible never chosen
    assert set(out[out.tier == 1].instance_id) <= set(sel.instance_id)   # all 6 resolved in
    assert select(_cands(), 7, seed=1).equals(out)            # deterministic


def test_select_samples_within_tier_when_oversubscribed():
    out = select(_cands(), 4, seed=3)
    assert out.selected.sum() == 4 and (out[out.selected].tier == 1).all()
