"""
Who sees a survey's consolidated report.

  1. Each consumer's feedback is approved by an Admin (Survey history > All surveys). Only approved
     feedback goes into the consolidated reports (api/product_feedback.py _analyzed_pairs).
  2. When a survey (round) has ended, its consolidated report waits in Survey history > Report
     approvals until an Admin approves it and sends it to the Super Admin.
  3. The Super Admin sees a survey's report (and its feedback) only while the report is exactly the
     one the Admin approved: if feedback is approved or rejected later, the report changes and the
     Admin approves it again.
"""

from __future__ import annotations

from typing import Iterable, Optional

from sqlalchemy.orm import Session

from app.database.models import ConsolidatedReport, SurveyRound


def _ids(values) -> list:
    return sorted(int(v) for v in (values or []))


def is_approved(survey_round: Optional[SurveyRound], report: Optional[ConsolidatedReport]) -> bool:
    """True when the Admin approved exactly this report of the survey."""
    if survey_round is None or report is None or not survey_round.report_approved_at:
        return False
    return _ids(survey_round.report_approved_ids) == _ids(report.response_ids)


def state(survey_round: SurveyRound, report: Optional[ConsolidatedReport]) -> str:
    """collecting | no_report | waiting | changed | sent"""
    if survey_round.status != "closed":
        return "collecting"
    if report is None:
        return "no_report"
    if is_approved(survey_round, report):
        return "sent"
    return "changed" if survey_round.report_approved_at else "waiting"


def approved_round_ids(db: Session, round_ids: Optional[Iterable[int]] = None) -> set:
    """The surveys whose current report the Admin approved."""
    q = db.query(SurveyRound).filter(SurveyRound.report_approved_at.isnot(None))
    if round_ids is not None:
        ids = [i for i in round_ids if i is not None]
        if not ids:
            return set()
        q = q.filter(SurveyRound.id.in_(ids))
    rounds = {r.id: r for r in q.all()}
    if not rounds:
        return set()
    reports = {r.round_id: r for r in db.query(ConsolidatedReport).filter(ConsolidatedReport.round_id.in_(list(rounds)))}
    return {rid for rid, r in rounds.items() if is_approved(r, reports.get(rid))}


def visible_response_ids(db: Session, product_ids: Optional[Iterable[int]] = None) -> set:
    """The feedback the Super Admin may see: the surveys in reports the Admin approved."""
    q = db.query(SurveyRound).filter(SurveyRound.report_approved_at.isnot(None))
    if product_ids is not None:
        q = q.filter(SurveyRound.product_id.in_(list(product_ids) or [-1]))
    rounds = {r.id: r for r in q.all()}
    if not rounds:
        return set()
    reports = {r.round_id: r for r in db.query(ConsolidatedReport).filter(ConsolidatedReport.round_id.in_(list(rounds)))}
    out = set()
    for rid, r in rounds.items():
        if is_approved(r, reports.get(rid)):
            out.update(_ids(r.report_approved_ids))
    return out
