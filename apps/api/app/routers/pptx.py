"""PowerPoint document routes (blank or from an uploaded `.pptx`), mounted by `office_docs`."""

from __future__ import annotations

import re

from app.routers.office_docs import Routes, router_for
from app.services import pptx_doc

router = router_for(Routes(
    slug="pptx",
    kind=pptx_doc.KIND,
    blank=pptx_doc.blank,
    blank_title="새 PowerPoint 문서",
    suffix=re.compile(r"\.pptx$", re.I),
    mime=lambda fmt: pptx_doc.PPTX_MIME,
))
