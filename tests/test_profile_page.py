"""The profile page: guided first-run setup and the editor."""

from streamlit.testing.v1 import AppTest

from company import load_profile
from tests.conftest import ROOT


def open_profile() -> AppTest:
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
    at.run()
    at.switch_page("views/profile.py").run()
    return at


def click(at, label):
    next(b for b in at.button if b.label == label).click().run()
    assert not at.exception, [e.value for e in at.exception]


def test_guided_setup_saves_a_profile(loaded_db):
    at = open_profile()
    assert not at.exception
    assert "Set up your company" in at.title[0].value
    at.text_input[0].input("Harbor Precision Machining (test)").run()
    click(at, "Next")
    at.multiselect[0].set_value(["332710"]).run()        # NAICS, picked by code (label shows the name)
    click(at, "Next")
    at.multiselect[0].set_value(["Small Business"]).run()
    click(at, "Next")
    click(at, "Save and find matches")
    p = load_profile()
    assert p["name"] == "Harbor Precision Machining (test)"
    assert p["naics_codes"] == ["332710"] and p["primary_naics"] == "332710"
    assert p["set_asides"] == ["Small Business"]


def test_guided_setup_requires_name_and_naics():
    at = open_profile()
    for _ in range(3):
        click(at, "Next")
    click(at, "Save and find matches")
    errors = " ".join(e.value for e in at.error)
    assert "company name" in errors and "NAICS" in errors
    assert load_profile() is None


def test_naics_picker_shows_names(loaded_db):
    at = open_profile()
    click(at, "Next")
    naics = at.multiselect[0]
    assert "332710 Machine Shops" in [naics.format_func(o) for o in naics.options] or \
        any("Machine Shops" in str(o) for o in naics.options)


def test_editor_saves_changes(loaded_db, it_profile):
    at = open_profile()
    assert "Company Profile" in at.title[0].value
    at.text_input[0].input("Bluefin Renamed (test)").run()
    click(at, "Save profile")
    assert load_profile()["name"] == "Bluefin Renamed (test)"
    assert any("Profile saved" in s.value for s in at.success)
