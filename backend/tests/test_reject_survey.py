"""An Admin rejects a survey instead of deleting it: it is kept (answers, analysis, recording) but
leaves every count and report; the survey person can be asked to take the feedback again."""

from conftest import auth, make_user
from test_product_check import _analyze, _in_report, catalog  # noqa: F401  (fixture)

from app.database.models import Notification, SurveyResponse


def test_rejecting_keeps_the_survey_but_takes_it_out_of_reports_and_counts(client, db, catalog, admin):  # noqa: F811
    alice = make_user(db)
    product = catalog["choc"]
    rid = _analyze(client, db, alice, product, "The dark chocolate was rich and smooth.")
    keep = _analyze(client, db, alice, product, "The dark chocolate was a bit bitter.")
    assert _in_report(db, product, rid)

    # A reason is required; survey persons can't reject.
    assert client.post(f"/product-feedback/surveys/{rid}/reject", headers=auth(admin), json={"reason": ""}).status_code == 422
    assert client.post(f"/product-feedback/surveys/{rid}/reject", headers=auth(alice), json={"reason": "Bad audio"}).status_code == 403

    r = client.post(f"/product-feedback/surveys/{rid}/reject", headers=auth(admin),
                    json={"reason": "  Consumer   didn't taste the product ", "retake": True})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "rejected" and r.json()["reject_reason"] == "Consumer didn't taste the product"
    assert client.post(f"/product-feedback/surveys/{rid}/reject", headers=auth(admin), json={"reason": "Again"}).status_code == 409

    db.expire_all()
    survey = db.get(SurveyResponse, rid)
    assert survey is not None and survey.status == "rejected" and survey.retake_requested == 1, "kept, never deleted"
    assert not _in_report(db, product, rid) and _in_report(db, product, keep)

    # The history shows why; the survey person was told to take it again.
    listed = client.get(f"/product-feedback/surveys?product_id={product.id}", headers=auth(admin)).json()
    row = next(s for s in listed["surveys"] if s["response_id"] == rid)
    assert row["status"] == "rejected" and row["rejection"]["retake"] is True and row["rejection"]["by"] == admin.name
    assert listed["analyzed_total"] == sum(1 for s in listed["surveys"] if s["status"] == "analyzed")
    note = db.query(Notification).filter_by(user_id=alice.id, kind="survey_rejected").one()
    assert "again" in note.message
    mine = client.get(f"/auth/me/surveys/{rid}", headers=auth(alice)).json()
    assert mine["rejection"]["reason"] == "Consumer didn't taste the product"

    # Restore: it counts and is in the report again.
    back = client.post(f"/product-feedback/surveys/{rid}/restore", headers=auth(admin))
    assert back.status_code == 200 and back.json()["status"] == "analyzed"
    db.expire_all()
    assert _in_report(db, product, rid) and db.get(SurveyResponse, rid).reject_reason is None
    assert client.post(f"/product-feedback/surveys/{rid}/restore", headers=auth(admin)).status_code == 409
