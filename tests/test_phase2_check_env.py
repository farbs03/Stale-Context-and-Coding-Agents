from phase2.check_env import parse_pins, served_model_ids, version_tuple


def test_parse_pins_ignores_comments():
    text = "# header\nmini-swe-agent==2.4.6\nSWEbench==5.0.2  # eval\n\nnotpinned\n"
    assert parse_pins(text) == {"mini-swe-agent": "2.4.6", "swebench": "5.0.2"}


def test_version_tuple():
    assert version_tuple("3.11.9") >= version_tuple("3.10")
    assert version_tuple("3.9.1") < version_tuple("3.10")


def test_served_model_ids():
    js = {"object": "list", "data": [{"id": "org/model-a"}, {"id": "org/model-b"}]}
    assert served_model_ids(js) == ["org/model-a", "org/model-b"]
    assert served_model_ids({}) == []
