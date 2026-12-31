import cv2
import numpy as np

from pdf2musescore.cleanup import flatten, skew


def staff_page():
    page = np.full((600, 800), 255, np.uint8)
    for y in range(100, 500, 100):
        for line in range(5):
            page[y + 12 * line : y + 12 * line + 2, 50:750] = 0
    return page


def test_skew_is_found():
    matrix = cv2.getRotationMatrix2D((400, 300), 1.5, 1.0)
    turned = cv2.warpAffine(staff_page(), matrix, (800, 600), borderValue=255)

    assert abs(skew(turned) + 1.5) < 0.2


def test_shadow_is_removed():
    shaded = (staff_page() * np.linspace(0.5, 1.0, 800)).astype(np.uint8)

    result = flatten(shaded)

    assert result[50, 20] > 240 and result[100, 100] < 60
