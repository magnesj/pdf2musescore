"""The runner lives in homr's environment, so homr is stubbed here."""

import importlib.util
import sys
from types import ModuleType, SimpleNamespace

import pytest

from pdf2musescore.engines.homr_engine import RUNNER


@pytest.fixture
def runner(monkeypatch):
    homr = ModuleType("homr")
    homr.main = ModuleType("homr.main")
    homr.staff_parsing = ModuleType("homr.staff_parsing")
    homr.staff_parsing._assign_parts = lambda systems: None
    rapidocr = ModuleType("rapidocr")
    rapidocr.RapidOCR = None
    for name, module in (
        ("homr", homr),
        ("homr.main", homr.main),
        ("homr.staff_parsing", homr.staff_parsing),
        ("rapidocr", rapidocr),
    ):
        monkeypatch.setitem(sys.modules, name, module)
    spec = importlib.util.spec_from_file_location("homr_runner", RUNNER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def system(*grand):
    return SimpleNamespace(staffs=[SimpleNamespace(is_grandstaff=g) for g in grand])


def test_extra_staff_is_taken_to_be_on_top(runner):
    systems = [system(False, False, True), system(False, False, False, True)]
    assert runner.assign_from_bottom(systems) == [(1, 2, 3), (0, 1, 2, 3)]


def test_no_alignment_when_the_piano_does_not_match(runner):
    assert runner.assign_from_bottom([system(False, True), system(False, False)]) is None


def test_a_lone_singing_staff_goes_to_the_top(runner):
    systems = [system(False, False, False, False, True), system(False, True)]
    assert runner.assign_from_bottom(systems) == [(0, 1, 2, 3, 4), (0, 4)]


def test_a_lone_staff_among_two_singing_staves_is_the_melody(runner):
    systems = [system(False), system(False, False)]
    assert runner.assign_from_bottom(systems) == [(0,), (0, 1)]
