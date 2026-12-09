import pytest

from app.prompts import get_prompt, list_prompts


def test_latest_version_and_render():
    p = get_prompt("feature_detection")
    assert p.id == f"feature_detection@v{p.version}"
    out = p.render(summary='{"clusters":[]}')
    assert '{"clusters":[]}' in out and "{{" not in out


def test_missing_variable_and_unknown_prompt():
    with pytest.raises(KeyError):
        get_prompt("feature_detection").render()
    with pytest.raises(KeyError):
        get_prompt("nope")
    with pytest.raises(KeyError):
        get_prompt("feature_detection", 99)


def test_explicit_version_and_listing():
    assert get_prompt("feature_detection", 1).version == 1
    assert 1 in list_prompts()["feature_detection_system"]
    assert get_prompt("feature_detection_system").render()