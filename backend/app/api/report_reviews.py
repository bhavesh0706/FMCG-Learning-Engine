"""
Approvals before the Super Admin sees anything (Survey history > Report approvals).

  1. An Admin approves (or rejects) each consumer's feedback in Survey history > All surveys
     (POST /product-feedback/surveys/{id}/approve | /reject). Only approved feedback goes into
     the consolidated reports.
  2. When a survey (round) has ended, its consolidated report waits here until an Admin approves
     it and sends it to the Super Admin. If feedback is approved or rejected later, the report
     changes and waits for approval again (services/report_approval.py).
  3. The Super Admin sees a survey's report, and the feedback in it, only once approved.

GET  /admin/report-reviews                        admins: every ended survey's report and its state
POST /admin/report-reviews/{round_id}/approve     admins: send the report to the Super Admin
GET  /org/surveys?product_id=&q=                  Super Admin: the feedback in approved reports
GET  /org/surveys/{id}                            Super Admin: one of them
"""

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.ownership import account
from app.database.database import get_db
from app.database.models import (Category, FeedbackRecord, Product, ReportReviewEvent, Respondent, SurveyAnswer,
                                 SurveyResponse, SurveyRound, User)
from app.services import audit

router = APIRouter(tags=["Report approvals"])

LABELS = {
    "generated": "Generated",
    "pending_admin": "Pending Admin review",
    "returned": "Returned to survey person",
    "forwarded": "Approved by Admin · forwarded to Super Admin",
    "reviewed": "Reviewed by Super Admin",
}


class NoteIn(BaseModel):
    note: Optional[str] = Field(default=None, max_length=2000)


def set_status(db: Session, response: SurveyResponse, to: str, me: dict, note: Optional[str] = None) -> None:
    db.add(ReportReviewEvent(response_id=response.id, from_status=response.report_status, to_status=to,
                             by_user_id=me.get("id"), by_name=me.get("name"), by_role=me.get("role"),
                             note=(note or "").strip()[:2000] or None))
    response.report_status = to
    response.report_status_at = datetime.utcnow()


def _notify(db: Session, user_ids, title: str, message: str, response: SurveyResponse) -> None:
    try:
        from app.services.notifications import notify

        notify(db, user_ids, "report_review", title, message,
               data={"response_id": response.id, "report_status": response.report_status, "label": LABELS.get(response.report_status)})
    except Exception as e:
        print(f"Report review notification failed: {e}", flush=True)


def _role_ids(db: Session, role: str) -> list:
    return [uid for (uid,) in db.query(User.id).filter(User.role == role, User.is_active == 1).all()]


def _history(db: Session, response_id: int) -> list:
    return [{"at": e.created_at.isoformat() + "Z", "from": e.from_status, "to": e.to_status, "label": LABELS.get(e.to_status, e.to_status),
             "by": e.by_name, "role": e.by_role, "note": e.note}
            for e in db.query(ReportReviewEvent).filter(ReportReviewEvent.response_id == response_id).order_by(ReportReviewEvent.id)]


def _row(db: Session, r: SurveyResponse, products: dict, cats: dict, people: dict, records: dict) -> dict:
    p = products.get(r.product_id)
    person = people.get(r.respondent_id)
    rec = records.get(r.id)
    return {
        "response_id": r.id, "status": r.status, "report_status": r.report_status,
        "report_label": LABELS.get(r.report_status or "", "Not generated yet"),
        "report_status_at": r.report_status_at.isoformat() + "Z" if r.report_status_at else None,
        "product_id": r.product_id, "product_name": p.name if p else None, "category_name": cats.get(p.category_id) if p else None,
        "recipe_version": r.recipe_version, "executive_name": r.executive_name,
        "created_at": r.created_at.isoformat() + "Z" if r.created_at else None,
        "customer": person.name if person else None,
        "city": (person.city or person.location) if person else None, "country": person.country if person else None,
        "respondent_type": person.respondent_type if person else None, "occupation": person.occupation if person else None,
        "sec_class": person.sec_class if person else None, "audience": r.audience,
        "feedback_id": rec.id if rec else None,
        "rating": rec.overall_rating if rec else None, "sentiment": rec.overall_sentiment if rec else None,
        "summary": (rec.overall_summary or "")[:400] if rec else None,
    }


def _rows(db: Session, responses: list) -> list:
    pids = {r.product_id for r in responses}
    products = {p.id: p for p in db.query(Product).filter(Product.id.in_(pids)).all()} if pids else {}
    cats = {c.id: c.name for c in db.query(Category).all()}
    people = {p.id: p for p in db.query(Respondent).filter(Respondent.id.in_({r.respondent_id for r in responses})).all()} if responses else {}
    records = {}
    if responses:
        for rec in db.query(FeedbackRecord).filter(FeedbackRecord.response_id.in_([r.id for r in responses])).order_by(FeedbackRecord.id):
            records[rec.response_id] = rec  # latest wins
    return [_row(db, r, products, cats, people, records) for r in responses]


def _response_or_404(db: Session, response_id: int) -> SurveyResponse:
    r = db.get(SurveyResponse, response_id)
    if r is None:
        raise HTTPException(status_code=404, detail="Survey not found.")
    return r


# ---------- admins: survey reports to approve ----------

STATE_LABELS = {
    "waiting": "Waiting for your approval",
    "changed": "Changed since you approved it",
    "sent": "Sent to the Super Admin",
}


def _round_rows(db: Session) -> list:
    from app.api.product_feedback import round_report_is_stale, round_reports
    from app.services import report_approval as A
    from app.services.rounds import done_counts

    rounds = db.query(SurveyRound).filter(SurveyRound.status == "closed").order_by(SurveyRound.closed_at.desc()).all()
    reports = round_reports(db, [r.id for r in rounds])
    done = done_counts(db, [r.id for r in rounds])
    pids = {r.product_id for r in rounds}
    products = {p.id: p for p in db.query(Product).filter(Product.id.in_(pids)).all()} if pids else {}
    cats = {c.id: c.name for c in db.query(Category).all()}
    # Feedback of each survey still waiting for an Admin's approval (not yet in its report).
    waiting = {}
    if rounds:
        for (rid,) in (db.query(SurveyResponse.round_id)
                       .filter(SurveyResponse.round_id.in_([r.id for r in rounds]),
                               SurveyResponse.status.in_(("submitted", "analyzed")),
                               SurveyResponse.approved_at.is_(None))):
            waiting[rid] = waiting.get(rid, 0) + 1
    out = []
    for r in rounds:
        report = reports.get(r.id)
        st = A.state(r, report)
        if st not in STATE_LABELS:
            continue  # no approved feedback yet: nothing to send
        p = products.get(r.product_id)
        out.append({
            "round_id": r.id, "round": r.number, "product_id": r.product_id,
            "product_name": p.name if p else None, "sku": p.sku if p else None,
            "category_name": cats.get(p.category_id) if p else None,
            "recipe_version": r.recipe_version, "target": r.target, "done": done.get(r.id, 0),
            "closed_at": _iso(r.closed_at), "closed_reason": r.closed_reason,
            "report_count": report.response_count, "rating": report.overall_rating,
            "generated_at": _iso(report.generated_at),
            "updating": round_report_is_stale(db, r.id, report),  # being rebuilt: approve once it's ready
            "waiting_feedback": waiting.get(r.id, 0),
            "state": st, "label": STATE_LABELS[st],
            "approved_at": _iso(r.report_approved_at), "approved_by": r.report_approved_by_name,
        })
    return out


def _iso(value):
    return value.isoformat() + "Z" if value else None


@router.get("/admin/report-reviews")
def admin_reviews(db: Session = Depends(get_db)):
    rows = _round_rows(db)
    to_approve = sum(1 for r in rows if r["state"] in ("waiting", "changed"))
    return {"counts": {"pending_admin": to_approve, "sent": sum(1 for r in rows if r["state"] == "sent")},
            "labels": STATE_LABELS, "reports": rows}


@router.post("/admin/report-reviews/{round_id}/approve")
def admin_approve(round_id: int, request: Request, db: Session = Depends(get_db)):
    from app.api.product_feedback import round_report, round_report_is_stale
    from app.services import report_approval as A

    me = account(request)
    survey_round = db.get(SurveyRound, round_id)
    if survey_round is None:
        raise HTTPException(status_code=404, detail="Survey not found.")
    report = round_report(db, round_id)
    st = A.state(survey_round, report)
    if st == "collecting":
        raise HTTPException(status_code=409, detail="This survey is still collecting responses. Approve its report once it ends.")
    if st == "no_report":
        raise HTTPException(status_code=409, detail="This survey has no report yet: approve its feedback first.")
    if st == "sent":
        raise HTTPException(status_code=409, detail="This report was already sent to the Super Admin.")
    if round_report_is_stale(db, round_id, report):
        raise HTTPException(status_code=409, detail="The report is being updated with the latest approved feedback. Try again in a minute.")
    survey_round.report_approved_at = datetime.utcnow()
    survey_round.report_approved_by_name = me.get("name")
    survey_round.report_approved_ids = sorted(int(i) for i in (report.response_ids or []))
    db.commit()
    product = db.get(Product, survey_round.product_id)
    name = product.name if product else "A product"
    audit.note(request, target_id=survey_round.id,
               summary=f"Approved the report of {name} Survey {survey_round.number} and sent it to the Super Admin")
    try:
        from app.services.notifications import notify

        notify(db, _role_ids(db, "client"), "report_review", f"Report ready: {name} · Survey {survey_round.number}",
               f"{me.get('name') or 'An Admin'} approved the consolidated report ({report.response_count} consumers).",
               data={"product_id": survey_round.product_id, "round": survey_round.number})
    except Exception as e:  # never lose the approval over a notification
        print(f"Report approval notification failed: {e}", flush=True)
    return {"round_id": survey_round.id, "state": "sent", "label": STATE_LABELS["sent"],
            "approved_at": _iso(survey_round.report_approved_at), "approved_by": survey_round.report_approved_by_name}


# ---------- Super Admin: every survey ----------

def _client(request: Request) -> dict:
    me = account(request)
    if me.get("role") != "client":
        raise HTTPException(status_code=403, detail="Only the Super Admin can open this.")
    return me


@router.get("/org/surveys")
def org_surveys(request: Request, status: Optional[str] = None, report_status: Optional[str] = None,
                product_id: Optional[int] = None, q: Optional[str] = None, limit: int = Query(300, ge=1, le=1000),
                db: Session = Depends(get_db)):
    _client(request)
    from app.services.report_approval import visible_response_ids

    # Only the feedback in reports an Admin approved and sent to the Super Admin.
    visible = sorted(visible_response_ids(db))
    query = db.query(SurveyResponse).filter(SurveyResponse.id.in_(visible or [-1]),
                                            SurveyResponse.status.notin_(("draft", "rejected")))
    if status:
        query = query.filter(SurveyResponse.status == status)
    if product_id:
        query = query.filter(SurveyResponse.product_id == product_id)
    rows = _rows(db, query.order_by(SurveyResponse.created_at.desc()).limit(limit).all())
    if q:
        needle = q.strip().lower()
        rows = [r for r in rows if needle in " ".join(str(r.get(k) or "") for k in ("product_name", "executive_name", "customer", "city", "country")).lower()]
    total = query.order_by(None).count() if not q else len(rows)
    return {"counts": {"total": total}, "labels": LABELS, "surveys": rows}


@router.get("/org/surveys/{response_id}")
def org_survey(response_id: int, request: Request, db: Session = Depends(get_db)):
    _client(request)
    from app.services.report_approval import visible_response_ids

    r = _response_or_404(db, response_id)
    if r.id not in visible_response_ids(db, [r.product_id]):
        raise HTTPException(status_code=404, detail="Survey not found.")
    out = _rows(db, [r])[0]
    rec = db.query(FeedbackRecord).filter(FeedbackRecord.response_id == r.id).order_by(FeedbackRecord.id.desc()).first()
    out["answers"] = [{"question": a.question_text, "type": a.question_type, "value": a.value}
                      for a in db.query(SurveyAnswer).filter(SurveyAnswer.response_id == r.id).order_by(SurveyAnswer.id)]
    out["analysis"] = {
        "summary": rec.overall_summary, "rating": rec.overall_rating, "sentiment": rec.overall_sentiment,
        "transcript": rec.transcript, "chapters": rec.chapters, "duration_seconds": rec.duration_seconds,
    } if rec else None
    out["history"] = _history(db, r.id)
    return out
