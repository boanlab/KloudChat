"""버전 기록 names each version by the edit that produced it."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from app.models.workspace import Artifact, ArtifactKind, ArtifactVersion
from app.routers import workspace


@pytest.mark.asyncio
async def test_each_version_shows_the_edit_that_made_it(monkeypatch):
    born, first, second = (datetime(2026, 1, day, tzinfo=UTC) for day in (1, 2, 3))
    artifact = Artifact(id="a", user_id="u", kind=ArtifactKind.xlsx, title="t", version=3,
                        created_at=born)
    # as `office_doc.save` writes them: the old body beside the new edit's summary
    rows = [ArtifactVersion(artifact_id="a", version=2, summary="v1로 되돌림", created_at=second),
            ArtifactVersion(artifact_id="a", version=1, summary="노트북 입력", created_at=first)]

    async def own(*_args):
        return artifact

    class Db:
        async def exec(self, _query):
            return SimpleNamespace(all=lambda: rows)

    monkeypatch.setattr(workspace, "_own", own)
    listed = await workspace.list_artifact_versions("a", SimpleNamespace(id="u"), Db())
    assert [(v.version, v.summary, v.created_at) for v in listed] == [
        (2, "노트북 입력", first), (1, "", born)]
