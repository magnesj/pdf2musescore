import numpy as np

from pdf2musescore.synthetic import damage


def test_damage_keeps_size_and_ink():
    page = np.full((200, 100), 255, np.uint8)
    page[100:103] = 0

    first = damage(page, np.random.default_rng(1))

    assert first.shape == page.shape
    assert first[95:110].min() < 120 < np.median(first)
    assert (first == damage(page, np.random.default_rng(1))).all()
