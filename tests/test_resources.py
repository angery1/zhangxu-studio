"""核对可下载的模板、离线图示和开发计时入口。"""

from ast import literal_eval
from base64 import b64decode
from io import BytesIO
import json
from pathlib import Path
import sys

from lxml import html
from PIL import Image
import pytest

from scripts import measure_pagination
from scripts.exercise_guide import exercise_guide
from studio import VERSION
from studio.presets import ENGINEERING, from_data, preset


def test_optional_long_table_template():
    template = Path(__file__).resolve().parents[1] / "docs" / "engineering-tables.json"
    data = json.loads(template.read_bytes())
    profile = from_data(data)
    expected = preset(ENGINEERING)
    expected.name = "工程报告 · 三线长表"
    expected.settings.three_line = True
    expected.settings.no_split = True
    expected.settings.repeat_header = True
    assert profile == expected
    assert profile.data() == data
    assert all(rule.color == "000000" for rule in profile.rules.values() if rule.enabled)


def test_offline_exercise_matches_all_four_pages():
    guide = exercise_guide(VERSION)
    assert "{{" not in guide
    doc = html.fromstring(guide)
    assert not doc.xpath("//script[@src] | //link[@href] | //img[@src and not(starts-with(@src,'data:'))]")
    pages = json.loads(doc.get_element_by_id("pictures").text)
    assert len(pages) == 2 and all(len(group) == 2 for group in pages)
    dimensions = {}
    for side, group in enumerate(pages):
        for page, image in enumerate(group, 1):
            prefix, encoded = image.split(",", 1)
            assert prefix == "data:image/png;base64"
            with Image.open(BytesIO(b64decode(encoded, validate=True))) as picture:
                assert picture.format == "PNG"
                # 离线指南以 216 dpi 渲染，每个 PDF 磅对应三个像素。
                dimensions[side, page] = picture.width / 3, picture.height / 3
                picture.verify()
    cases = literal_eval(guide.split("const topics=", 1)[1].split("const $=", 1)[0].strip())
    assert len(cases) == len({case[0] for case in cases}) == 11
    for _, page, _, _, _, _, before, after, _ in cases:
        for side, highlights in enumerate((before, after)):
            width, height = dimensions[side, page]
            assert highlights
            for left, top, right, bottom in highlights:
                assert 0 <= left < right <= width
                assert 0 <= top < bottom <= height


def test_timing_script_rejects_unknown_input(monkeypatch, tmp_path):
    source = tmp_path / "其他文稿.docx"
    source.write_bytes(b"other report")
    monkeypatch.setattr(sys, "argv", ["measure_pagination.py", "--example", str(source)])
    monkeypatch.setattr(measure_pagination, "benchmark", lambda *_: pytest.fail("其他文稿不应被自动确认"))
    with pytest.raises(SystemExit) as exc:
        measure_pagination.main()
    assert exc.value.code == 2
    assert source.read_bytes() == b"other report"
