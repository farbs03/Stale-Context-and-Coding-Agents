import pytest

from phase2.endpoint import EndpointOutage, is_outage_error, make_model_class, wait_for_endpoint
from phase2.run import CONTEXT_WINDOW_EXIT, normalize_exit


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def test_wait_returns_immediately_when_up():
    clock = FakeClock()
    assert wait_for_endpoint(lambda: True, 600, sleep=clock.sleep, clock=clock) == 0.0


def test_wait_polls_until_up():
    clock = FakeClock()
    answers = iter([False, False, False, True])
    waited = wait_for_endpoint(lambda: next(answers), 600, poll_s=30, sleep=clock.sleep, clock=clock)
    assert waited == 90.0


def test_wait_times_out():
    clock = FakeClock()
    with pytest.raises(EndpointOutage):
        wait_for_endpoint(lambda: False, 100, poll_s=30, sleep=clock.sleep, clock=clock)
    assert clock.t >= 100


def test_is_outage_error_by_class_name():
    class APIConnectionError(Exception):
        pass

    class Timeout(APIConnectionError):  # subclass of an outage type counts too
        pass

    class BadRequestError(Exception):
        pass

    assert is_outage_error(APIConnectionError())
    assert is_outage_error(Timeout())
    assert not is_outage_error(BadRequestError())
    assert not is_outage_error(ValueError())


def test_normalize_exit():
    assert normalize_exit("ContextWindowExceededError", "x") == CONTEXT_WINDOW_EXIT
    assert normalize_exit("BadRequestError", "This model's maximum context length is 65536") \
        == CONTEXT_WINDOW_EXIT
    assert normalize_exit("BadRequestError", "invalid tool schema") == "BadRequestError"
    assert normalize_exit("Submitted", None) == "Submitted"


# ---- model wrapper (needs mini-swe-agent; installed in the WSL runner env)
class APIConnectionError(Exception):
    pass


def _model_with(monkeypatch, outcomes, probe_answers):
    """Patch LitellmModel.query to replay `outcomes` (exceptions or return values)."""
    lm = pytest.importorskip("minisweagent.models.litellm_model")
    seq = iter(outcomes)

    def fake_query(self, messages, **kw):
        o = next(seq)
        if isinstance(o, BaseException):
            raise o
        return o

    monkeypatch.setattr(lm.LitellmModel, "query", fake_query)
    probes = iter(probe_answers)
    slept = []
    cls = make_model_class(lambda: next(probes), max_wait_s=3600, sleep=slept.append)
    return cls(model_name="hosted_vllm/x"), slept


def test_model_waits_out_outage_and_resends(monkeypatch):
    model, slept = _model_with(monkeypatch, [APIConnectionError("down"), {"ok": 1}],
                               probe_answers=[False, False, True])
    assert model.query([]) == {"ok": 1}
    assert len(model.outages) == 1
    assert model.outages[0]["error"] == "APIConnectionError"
    assert model.outages[0]["endpoint_was_up"] is False
    assert slept  # it polled


def test_model_reraises_non_outage_errors(monkeypatch):
    model, _ = _model_with(monkeypatch, [ValueError("bad")], probe_answers=[])
    with pytest.raises(ValueError):
        model.query([])
    assert model.outages == []


def test_model_gives_up_after_repeated_failures_with_healthy_endpoint(monkeypatch):
    errs = [APIConnectionError(str(i)) for i in range(10)]
    model, _ = _model_with(monkeypatch, errs, probe_answers=[True] * 10)
    with pytest.raises(APIConnectionError):
        model.query([])
    assert len(model.outages) == 3  # MAX_HEALTHY_FAILURES resends, then re-raise
