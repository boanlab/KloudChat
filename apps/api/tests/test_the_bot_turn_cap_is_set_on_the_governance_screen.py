"""The instance-wide cap on published-bot turns at once is the admin's, on the governance screen."""

from __future__ import annotations

import pytest
from pydantic import ValidationError
from test_strict_local_priority import _admin, _Db, _request, catalogue  # noqa: F401

from app.models.governance import Governance
from app.routers import usage as usage_router
from app.schemas.admin import GovernanceIn


@pytest.mark.asyncio
async def test_the_bot_turn_cap_is_read_and_saved(catalogue) -> None:  # noqa: F811
    policy = Governance()
    assert (await usage_router.get_governance(_admin(), _Db(policy)))[
        "publishedConcurrencyMax"] == 16
    await usage_router.put_governance(GovernanceIn(published_concurrency_max=40), _request(),
                                      _admin(), _Db(policy))
    assert policy.published_concurrency_max == 40
    # Saving another switch leaves it as it was.
    await usage_router.put_governance(GovernanceIn(intent_filter=True), _request(), _admin(),
                                      _Db(policy))
    assert policy.published_concurrency_max == 40


@pytest.mark.parametrize("value", [0, 1001])
def test_the_bot_turn_cap_stays_within_bounds(value) -> None:
    with pytest.raises(ValidationError):
        GovernanceIn(published_concurrency_max=value)
    lowest = GovernanceIn.model_validate({"publishedConcurrencyMax": 1})
    assert lowest.published_concurrency_max == 1
