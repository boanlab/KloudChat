"""A Korean ask over an English paper gets an explicit Korean-output rule."""

from __future__ import annotations

from app.services.context import korean_over_foreign_material

PAPER = "High throughput serving of large language models requires batching requests. " * 12


def test_the_rule_is_for_korean_asks_over_english_material() -> None:
    ask = "아래 논문의 앞부분만 근거로 발표 슬라이드 8장을 만들어 줘."
    assert "Korean" in korean_over_foreign_material(ask, [PAPER])
    assert "Korean" in korean_over_foreign_material(f"{ask}\n\n{PAPER}", None)
    assert korean_over_foreign_material(ask, ["한국어 자료입니다. " * 50]) == ""
    assert korean_over_foreign_material("Make eight slides from the paper.", [PAPER]) == ""
