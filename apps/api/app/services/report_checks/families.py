"""Which checks each document kind has."""

from __future__ import annotations

from collections.abc import Callable

from app.services.report_checks.blanks import count_labels, material_blanks
from app.services.report_checks.careers import career_numbers
from app.services.report_checks.compare import comparison_cells, comparison_recommendation
from app.services.report_checks.dates import lead_time_dates
from app.services.report_checks.gaejo import gaejo_style
from app.services.report_checks.minutes import minutes_list_rows, minutes_rows, minutes_unsourced
from app.services.report_checks.quote import quote_totals
from app.services.report_checks.record import Prepass
from app.services.report_checks.rfp import proposal_schedule
from app.services.report_checks.staffing import staff_counts
from app.services.verify import Check, Doc


def _quote_totals_check(pre: Prepass) -> Check | None:
    if not pre.quote:
        return None
    quote = pre.quote

    async def proposal_quote(doc: Doc):
        return await quote_totals(doc, quote)

    return proposal_quote


def _proposal_schedule_check(pre: Prepass) -> Check | None:
    if not pre.rfp:
        return None
    rfp = pre.rfp

    async def proposal_check(doc: Doc):
        return await proposal_schedule(doc, rfp)

    return proposal_check


def _lead_dates_check(pre: Prepass) -> Check | None:
    if not pre.lead:
        return None
    lead = pre.lead

    async def lead_check(doc: Doc):
        return await lead_time_dates(doc, lead)

    return lead_check


def _minutes_rows_check(pre: Prepass) -> Check:
    dates = pre.dates

    async def minutes_check(doc: Doc):
        table_rows, _ = await minutes_rows(doc, dates)
        list_rows, _ = await minutes_list_rows(doc, dates)
        return table_rows + list_rows + minutes_unsourced(doc), {}

    return minutes_check


def _compare_cells_check(pre: Prepass) -> Check:
    scored, musts = pre.scores, pre.musts

    async def compare_check(doc: Doc):
        cell_findings, _ = await comparison_cells(doc, scored)
        advice, _ = await comparison_recommendation(doc, musts, scored)
        return cell_findings + advice, {}

    return compare_check


def _career_numbers_check(pre: Prepass) -> Check:
    periods = pre.periods

    async def career_check(doc: Doc):
        return await career_numbers(doc, periods)

    return career_check


def _staff_counts_check(pre: Prepass) -> Check | None:
    if not pre.staff:
        return None
    roles = pre.staff

    async def staff_check(doc: Doc):
        return await staff_counts(doc, roles)

    return staff_check


CHECK_FAMILIES: dict[str, Callable[[Prepass], Check | None]] = {
    "quote-totals": _quote_totals_check,
    "proposal-schedule": _proposal_schedule_check,
    "gaejo-style": lambda pre: gaejo_style,
    "lead-dates": _lead_dates_check,
    "minutes-rows": _minutes_rows_check,
    "compare-cells": _compare_cells_check,
    "career-numbers": _career_numbers_check,
    "staff-counts": _staff_counts_check,
    "material-blanks": lambda pre: material_blanks,
    "count-labels": lambda pre: count_labels,
}


def checks(pre: Prepass | None) -> list[Check]:
    """Code checks from pipeline settings (structure-implied first); run before and after repair."""
    if pre is None:
        return []
    built = [CHECK_FAMILIES[name](pre) for name in pre.settings.code_checks]
    return [check for check in built if check is not None]
