"""Marcas de versión en el nombre (4.0.0): `read_version_name`. `parse_version` se prueba en `test_versions.py`."""

import pytest

from doc_organize.context import versions
from doc_organize.utils.version_names import parse_version, read_version_name


@pytest.mark.parametrize(
    ("name", "base", "numbers"),
    [
        ("manual_v2.docx", "manual", (2,)),
        ("Manual v1.2.0.docx", "manual", (1, 2)),
        ("manual_calidad rev 3.docx", "manual_calidad", (3,)),
        ("informe (v2) ventas.docx", "informe ventas", (2,)),
        ("manual_v2_calidad.docx", "manual_calidad", (2,)),
        ("manual_v2_final.docx", "manual", (2,)),
        ("manual_final_v2.docx", "manual", (2,)),
        ("manual_v2 - copia.docx", "manual", (2,)),
        ("informe-final.docx", "informe", None),
        ("informe (borrador).docx", "informe", None),
        ("informe draft.docx", "informe", None),
        ("informe - copia (2).docx", "informe", None),
        ("informe (1).docx", "informe", None),
        ("C++_v2.docx", "c++", (2,)),
        ("Отчет_v2.docx", "отчет", (2,)),
    ],
)
def test_marks_are_removed_from_the_base(name: str, base: str, numbers: tuple[int, ...] | None) -> None:
    result = read_version_name(name)
    assert (result.base, result.numbers, result.marked) == (base, numbers, True)


@pytest.mark.parametrize(
    "name",
    [
        "semifinal.docx",
        "fotocopia.docx",
        "Acta (2024).docx",
        "Acta_2023.docx",
        "ISO_9001_v2015.docx",
        "final.docx",
        "v2.docx",
        "(1).docx",
        "informe.docx",
    ],
)
def test_names_without_a_mark_keep_their_whole_name(name: str) -> None:
    result = read_version_name(name)
    assert (result.base, result.numbers, result.marked) == (name.rsplit(".", 1)[0].casefold(), None, False)


def test_context_still_exposes_parse_version() -> None:
    assert versions.parse_version is parse_version
    assert "parse_version" in versions.__all__
