from pdf2musescore.compare import _System, compare, increasing

SYSTEMS = [_System(1, 1, 100), _System(1, 5, 400), _System(1, 9, 700), _System(1, 13, 1000)]


def test_numbers_above_or_below_the_system_agree():
    assert compare(SYSTEMS, [(1, 370, 5), (1, 670, 9)]) == []
    assert compare(SYSTEMS, [(1, 430, 5), (1, 730, 9)]) == []


def test_a_lasting_shift_is_reported_once():
    flags = compare(SYSTEMS, [(1, 370, 5), (1, 670, 11), (1, 970, 15)])

    assert [(f.measure, f.reason.split(" may")[0]) for f in flags] == [(9, "2 bars")]


def test_one_odd_number_is_ignored():
    assert compare(SYSTEMS, [(1, 370, 40), (1, 670, 9)]) == []


def test_time_signatures_are_not_bar_numbers():
    printed = [(1, 1, 5), (1, 2, 3), (1, 3, 4), (1, 4, 9), (1, 5, 13)]

    assert [n for _, _, n in increasing(printed)] in ([5, 9, 13], [3, 4, 9, 13])
