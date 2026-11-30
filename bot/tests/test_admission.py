import admission


def test_overall_text_has_numbers_and_disclaimer():
    t = admission.overall_text(admission.load())
    assert "2025" in t and "принят" in t.lower()


def test_direction_block_economics():
    b = admission.direction_block(admission.load(), "Экономика")
    assert "132" in b and "565" in b


def test_unknown_direction_empty():
    assert not admission.direction_block(admission.load(), "Нет такого")
