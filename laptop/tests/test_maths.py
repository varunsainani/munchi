import pytest

from munchi.maths import as_sum, nice, work_out, written


@pytest.mark.parametrize("said,answer", [
    ("what is 45 times 12", "540"), ("45 x 12", "540"), ("forty five into twelve", "540"), ("How much is 15 percent of 2300?", "345"), ("what's 18% of 4500", "810"),
    ("one thousand two hundred plus three hundred fifty", "1,550"), ("100 divided by 8", "12.5"), ("what is the square root of 144", "12"), ("2 to the power of 10", "1,024"),
    ("7 squared", "49"), ("half of 90", "45"), ("double 35", "70"), ("12 plus 8 times 2", "28"), ("calculate 3 point 5 times 2", "7"), ("10 divided by 3", "3.3333"),
    ("25 minus 40", "-15"), ("two lakh divided by four", "50,000"), ("9 × 9 equals", "81"), ("how much is 3 lakh divided by 12", "25,000"),
    ("1.5 lakh minus 50 thousand", "100,000"), ("2 thousand 5 hundred plus 1", "2,501"), ("two thousand five hundred times two", "5,000"), ("1 crore divided by 4", "2,500,000"),
])
def test_spoken_sums(said, answer):
    found = as_sum(said)
    assert found and nice(work_out(found)) == answer


@pytest.mark.parametrize("said", [
    "what is the time", "set the volume to 50 percent", "remind me in 10 minutes", "what is 45", "5 divided by 0", "open 2 windows", "call 03001234567", "9 to the power of 999999", "",
])
def test_not_sums(said):
    assert as_sum(said) is None


@pytest.mark.parametrize("nasty", ["__import__('os')", "().__class__", "9**9**9**9", "open('x')"])
def test_only_sums_can_run(nasty):
    with pytest.raises((ValueError, SyntaxError, OverflowError)):
        work_out(nasty)


def test_looks_like_on_paper():
    assert written("45 * 12") == "45 × 12" and written("15 / 100 * 2300") == "15% of 2300" and written("2 ** 10") == "2^10"
