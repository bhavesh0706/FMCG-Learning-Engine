"""Respondent form rules: the plan fixes the audience, occupations follow the respondent type."""
from conftest import PLAN_DATES, _unique, attach_process_file, auth, make_user, survey_end

from app.database.models import ActionPlan, SurveyResponse
from app.services.masters import seed_defaults


def test_occupations_follow_the_respondent_type(client, db, admin):
    seed_defaults()
    occ = {o["name"]: o for o in client.get("/masters", headers=auth(admin)).json()["occupation"]}
    assert "Retailer" not in occ["Student"]["respondent_types"] and "Retailer" in occ["Business owner"]["respondent_types"]
    # the Admin changes the mapping; unknown types are refused
    r = client.patch(f"/admin/masters/occupation/{occ['Student']['id']}", headers=auth(admin), json={"respondent_types": ["end consumer"]})
    assert r.status_code == 200 and r.json()["respondent_types"] == ["End consumer"]
    assert client.patch(f"/admin/masters/occupation/{occ['Student']['id']}", headers=auth(admin),
                        json={"respondent_types": ["Astronaut"]}).status_code == 400


def test_the_survey_plans_audience_is_used(client, db, admin):
    org = make_user(db, role="client")
    cid = client.post("/categories", headers=auth(org), json={"name": _unique("Snacks ")}).json()["id"]
    pid = client.post("/products", headers=auth(org), json={"category_id": cid, "name": _unique("Chips ")}).json()["id"]
    client.put(f"/products/{pid}/recipe", headers=auth(org), json={"batch_kg": 100, "batch_size": "100 kg",
               "ingredients": [{"name": "Potato", "quantity": "100", "unit": "kg"}]})
    attach_process_file(client, auth(org), pid)
    for t in ("Taste?", "Crunch?", "Salt?", "Price?", "Buy again?"):
        client.post(f"/products/{pid}/questions", headers=auth(org), json={"text": t, "question_type": "rating"})
    prj = client.post("/org/projects", headers=auth(org), json={"project_name": "Study", "category_id": cid, "product_id": pid,
                                                                 "total_target": 5}).json()["id"]
    plan = client.post(f"/org/projects/{prj}/plans", headers=auth(org), json={**PLAN_DATES, "target": 5, "audience": "internal"}).json()["plans"][0]
    person = make_user(db, name=_unique("Riya "))
    # kick off first: the Admin allocates the team after it
    assert client.post(f"/org/projects/{prj}/start", headers=auth(org), json={"due_date": survey_end(client, auth(org), prj)}).status_code == 200
    assert client.put(f"/admin/action-plans/{plan['id']}/members", headers=auth(admin),
                      json={"members": [{"user_id": person.id, "target": 5}]}).status_code == 200
    mine = next(p for p in client.get("/my/action-plans", headers=auth(person)).json()["plans"] if p["product_id"] == pid)
    assert mine["audience"] == "internal", "the form shows the plan's audience, fixed"
    who = client.post("/surveys/respondents", headers=auth(person), json={"name": "Priya Shah", "consent_given": True})
    assert who.status_code in (200, 201), who.text
    made = client.post("/surveys/responses", headers=auth(person), json={"product_id": pid, "respondent_id": who.json()["id"],
                                                                         "audience": "external"})
    assert made.status_code in (200, 201), made.text
    db.expire_all()
    assert db.get(SurveyResponse, made.json()["id"]).audience == "internal", "the plan's audience, not the one sent"
    assert db.get(ActionPlan, plan["id"]).audience == "internal"