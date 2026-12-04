import pytest

from lva.checks import Checker, control_html, contrast
from lva.seeded import cases


@pytest.fixture(scope="module")
def ck():
    with Checker() as c:
        yield c


def test_control_passes(ck):
    assert ck.check(control_html(), "control").passed


@pytest.mark.parametrize("cid,what,html,must", list(cases()), ids=[c[0] for c in cases()])
def test_seeded(ck, cid, what, html, must):
    r = ck.check(html, cid)
    if must:
        assert must in r.failed, r.findings
    else:
        assert r.passed, r.findings


def test_contrast_math():
    assert round(contrast((0, 0, 0), (255, 255, 255)), 1) == 21.0
