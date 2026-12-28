"""Every stage name and status word a run shows has an English entry in the web dictionary."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.pipeline import labels, stage

WEB = Path(__file__).resolve().parents[2] / "web/src/lib"


@pytest.mark.skipif(not WEB.is_dir(), reason="the web app is not checked out here")
def test_every_stage_name_has_english() -> None:
    dictionary = "".join((WEB / f"{name}.ts").read_text(encoding="utf-8")
                         for name in ("i18n", "i18nUi", "i18nCatalog"))
    shown = {*labels.LABELS.values(), *stage.STATUS_WORDS.values()}
    missing = [text for text in sorted(shown)
               if f"'{text}':" not in dictionary and f" {text}:" not in dictionary]
    assert missing == []
