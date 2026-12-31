import json

import pymupdf
from lxml import etree

from pdf2musescore.repair.layout import set_layout


def test_a4_title_and_composer(tmp_path):
    xml = tmp_path / "a.musicxml"
    xml.write_text(
        "<score-partwise><work><work-title>Jul</work-title></work><part-list/></score-partwise>",
        encoding="utf-8",
    )
    pdf = tmp_path / "a.pdf"
    document = pymupdf.open()
    document.new_page(width=595, height=842)
    document.save(pdf)
    (tmp_path / "homr").mkdir()
    (tmp_path / "homr" / "page-001.ocr.json").write_text(
        json.dumps({"size": [1000, 1400], "words": [
            ["Kim", 700, 100, 750, 120], ["Arnesen", 760, 100, 900, 120], ["mp", 800, 200, 830, 220],
        ]}),
        encoding="utf-8",
    )
    (tmp_path / "homr" / "page-001.heads.json").write_text(
        json.dumps([{"lines": [300, 310, 320, 330, 340], "notes": []}]), encoding="utf-8"
    )

    set_layout(xml, pdf, tmp_path)

    root = etree.parse(str(xml)).getroot()
    assert root.findtext("defaults/scaling/millimeters") == "7.50"
    assert root.findtext("defaults/page-layout/page-width") == "1120"
    assert [c.text for c in root.iter("credit-words")] == ["Jul", "Kim Arnesen"]
