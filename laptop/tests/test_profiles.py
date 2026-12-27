import json

import pytest

from munchi.profiles import matching, profiles


@pytest.fixture
def known(tmp_path):
    rows = {"Default": ("Nadia Example", "Nadia Example"), "Profile 1": ("campus.edu", "Nadia"), "Profile 14": ("Work", "Office"),
            "Profile 20": ("client.com", "Tech"), "Profile 25": ("campus.edu", "Bilal"), "Profile 28": ("campus.edu", "Hina")}
    cache = {k: {"name": n, "gaia_given_name": w, "user_name": f"{w}@secret.example"} for k, (n, w) in rows.items()}
    (tmp_path / "Local State").write_text(json.dumps({"profile": {"info_cache": cache}}))
    return profiles(tmp_path)


@pytest.mark.parametrize("said,folders", [
    ("work", ["Profile 14"]), ("my Work", ["Profile 14"]), ("Bilal", ["Profile 25"]), ("campus bilal", ["Profile 25"]),
    ("campus", ["Profile 1", "Profile 25", "Profile 28"]), ("kampus", ["Profile 1", "Profile 25", "Profile 28"]),
    ("client", ["Profile 20"]), ("nadia example", ["Default"]), ("banana", []), ("", []), ("banadia", ["Default"]),
])
def test_profile_by_name(known, said, folders):
    assert [p.folder for p in matching(said, known)] == folders


def test_same_names_are_told_apart_without_showing_an_email(known):
    labels = [p.label for p in known]
    assert "campus.edu (Bilal)" in labels and "Work" in labels and not any("@" in label for label in labels)


def test_no_chrome_is_fine(tmp_path):
    assert profiles(tmp_path) == []
