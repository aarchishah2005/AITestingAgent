from app.services.uml.mermaid_utils import IdMap, ident, label


def test_ident():
    assert ident("profile.bio") == "profile_bio"
    assert ident("1a") == "n_1a"
    assert ident("") == "n"


def test_label_strips_mermaid_breakers_and_truncates():
    assert label('a "b" <c>; d|e') == "a b c d e"
    out = label("x" * 100, 10)
    assert len(out) == 10 and out.endswith("...")


def test_idmap_is_stable_and_unique_case_insensitively():
    ids = IdMap()
    a = ids.get("k1", "User")
    b = ids.get("k2", "user")
    assert a == "User" and b == "user_2" and ids.get("k1", "zzz") == a