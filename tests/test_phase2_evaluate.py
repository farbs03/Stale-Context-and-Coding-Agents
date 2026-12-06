import json

from phase2.evaluate import RESULT_COLUMNS, model_label, prediction, read_verdict, result_row


def _report(tmp_path, iid, **fields):
    p = tmp_path / "report.json"
    p.write_text(json.dumps({iid: fields}), encoding="utf-8")
    return p


def test_prediction_label_has_no_slash():
    p = prediction("django__django-1", "stale_structure", 2, "diff --git a/x b/x\n")
    assert p["model_name_or_path"] == model_label("stale_structure", 2) == "p2_stale_structure_s2"
    assert "/" not in p["model_name_or_path"]


def test_read_verdict_resolved(tmp_path):
    p = _report(tmp_path, "i", patch_successfully_applied=True, resolved=True, infra_failure=False)
    assert read_verdict(p, "i") == {"resolved": True, "eval_status": "evaluated"}


def test_read_verdict_unresolved(tmp_path):
    p = _report(tmp_path, "i", patch_successfully_applied=True, resolved=False)
    assert read_verdict(p, "i") == {"resolved": False, "eval_status": "evaluated"}


def test_read_verdict_patch_not_applied(tmp_path):
    p = _report(tmp_path, "i", patch_successfully_applied=False, resolved=False)
    assert read_verdict(p, "i")["eval_status"] == "patch_failed_to_apply"


def test_read_verdict_infra_and_missing_have_no_verdict(tmp_path):
    p = _report(tmp_path, "i", infra_failure=True, resolved=False)
    assert read_verdict(p, "i") == {"resolved": None, "eval_status": "infra_failure"}
    assert read_verdict(tmp_path / "nope.json", "i") == {"resolved": None,
                                                         "eval_status": "harness_error"}


def test_result_row_joins_meta_and_eval():
    meta = {"instance_id": "i", "condition": "none", "seed": 0, "status": "done",
            "wall_time_s": 100.0, "active_time_s": 70.0, "outages": [{"wait_s": 30.0}]}
    row = result_row(meta, {"resolved": True, "eval_status": "evaluated", "harness_run_id": "r"})
    assert list(row) == RESULT_COLUMNS
    assert row["resolved"] is True and row["n_outages"] == 1 and row["interrupted"] is True
    assert row["active_time_s"] == 70.0
    unevaluated = result_row({**meta, "outages": []}, None)
    assert unevaluated["eval_status"] == "not_evaluated" and unevaluated["resolved"] is None
