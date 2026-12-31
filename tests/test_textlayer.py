import json

import pymupdf

from pdf2musescore.repair.textlayer import _MUSIC_FONTS, use_text_layer


def make(tmp_path, picture=False):
    document = pymupdf.open()
    page = document.new_page(width=200, height=100)
    if picture:
        pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 20, 10), False)
        page.insert_image(page.rect, pixmap=pixmap)
    page.insert_text((10, 30), "Plenty of ordinary words printed on this page,", fontsize=8)
    page.insert_text((10, 60), "dis", fontsize=8)
    page.insert_text((24, 60), "tance", fontsize=8)
    page.draw_line((19, 58), (22, 58))  # a drawn hyphen
    page.draw_line((60, 90), (64, 90))  # far from any text
    pdf = tmp_path / "a.pdf"
    document.save(pdf)
    ocr = tmp_path / "a.ocr.json"
    ocr.write_text(json.dumps({"size": [400, 200], "words": [["x", 0, 0, 1, 1]]}))
    return pdf, ocr


def test_the_pdf_text_replaces_the_ocr(tmp_path):
    pdf, ocr = make(tmp_path)

    assert use_text_layer(pdf, 1, ocr)

    words = json.loads(ocr.read_text())["words"]
    assert [w[0] for w in words][-3:] == ["dis", "tance", "-"]
    assert words[0][1] == 20 and words[0][2] < 60 < words[0][4]


def test_a_scan_keeps_the_ocr(tmp_path):
    pdf, ocr = make(tmp_path, picture=True)

    assert not use_text_layer(pdf, 1, ocr)


def test_music_fonts_are_not_text():
    font = lambda name: _MUSIC_FONTS.search(name)
    assert all(map(font, ["Emmentaler-20", "Bravura", "Leland", "Opus", "ABCDEF+Maestro"]))
    assert not any(map(font, ["CenturySchL-Roma", "DejaVuSans", "LelandText", "Opus Text"]))
