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


def test_a_retake_keeps_the_product_open_to_its_survey_person_after_the_survey_ended(db, catalog):  # noqa: F811
    from datetime import datetime

    from app.database.models import Respondent, SurveyRound
    from app.services.product_access import retake_done, round_for_survey, visible_product_ids

    alice = make_user(db)
    product = catalog["choc"]
    ended = SurveyRound(product_id=product.id, number=9, status="closed", recipe_version=1, target=5,
                        closed_at=datetime(2020, 1, 1))
    db.add(ended)
    db.flush()
    person = Respondent(name="Retake Consumer", consent_given=1)
    db.add(person)
    db.flush()
    rejected = SurveyResponse(product_id=product.id, round_id=ended.id, respondent_id=person.id, user_id=alice.id,
                              status="rejected", retake_requested=1, rejected_at=datetime.utcnow())
    db.add(rejected)
    db.commit()

    # Asked to take it again: the ended survey's product is open to alice (and to nobody else).
    assert product.id in visible_product_ids(db, alice)
    assert round_for_survey(db, alice, product.id).id == ended.id
    assert product.id not in visible_product_ids(db, make_user(db))

    # Once the new feedback is submitted, the retake is answered and the product closes again.
    again = SurveyResponse(product_id=product.id, round_id=ended.id, respondent_id=person.id, user_id=alice.id,
                           status="submitted")
    db.add(again)
    db.commit()
    retake_done(db, again)
    db.expire_all()
    assert db.get(SurveyResponse, rejected.id).retake_requested == 2
    assert product.id not in visible_product_ids(db, alice)
    assert round_for_survey(db, alice, product.id) is None
