"""Deleting a team member (only without surveys) and letters-only person names."""
import pytest
from conftest import auth, make_user

from app.database.models import Respondent, User
from app.services.text_limits import clean_person_name


def _member(client, admin, name="Riya Singh", mobile="9811122233"):
    r = client.post("/admin/users", headers=auth(admin), json={"name": name, "mobile": mobile, "password": "Field2026pass",
                                                               "role": "executive"})
    return r


def test_a_member_without_surveys_can_be_deleted(client, db, admin):
    r = _member(client, admin, mobile="9811100001")
    assert r.status_code == 201, r.text
    uid = r.json()["user"]["id"]
    assert client.delete(f"/admin/users/{uid}", headers=auth(admin)).status_code == 200
    db.expire_all()
    assert db.get(User, uid) is None


def test_a_member_with_surveys_is_deleted_and_the_surveys_keep_their_name(client, db, admin, product):
    from app.database.models import SurveyResponse

    person = make_user(db, role="executive")
    pid_, name = person.id, person.name
    respondent = Respondent(name="Customer", created_by=person.id)
    db.add(respondent)
    db.commit()
    resp = SurveyResponse(product_id=product.id, respondent_id=respondent.id, user_id=person.id, status="submitted")
    db.add(resp)
    db.commit()
    resp_id = resp.id
    r = client.delete(f"/admin/users/{pid_}", headers=auth(admin))
    assert r.status_code == 200 and r.json()["surveys_kept"] == 1
    db.expire_all()
    assert db.get(User, pid_) is None
    kept = db.get(SurveyResponse, resp_id)
    assert kept is not None and kept.executive_name == name, "the survey stays, under their name"


def test_admins_cannot_delete_themselves(client, admin):
    assert client.delete(f"/admin/users/{admin.id}", headers=auth(admin)).status_code == 400


@pytest.mark.parametrize("bad", ["Riya 2", "Riya.Singh", "R@ya", "Riya_Singh", "Riya-Singh"])
def test_member_names_take_letters_only(client, admin, bad):
    r = _member(client, admin, name=bad, mobile="9811100002")
    assert r.status_code == 422 and "letters only" in r.text


def test_names_in_other_scripts_are_letters():
    assert clean_person_name("  प्रिया   शर्मा ") == "प्रिया शर्मा"
    assert clean_person_name("Mr. Sharma 2") == "Mr Sharma"


def test_the_admin_edits_a_members_details(client, db, admin):
    uid = _member(client, admin, mobile="9811100031").json()["user"]["id"]
    other = _member(client, admin, name="Kabir Rao", mobile="9811100032").json()["user"]["id"]
    ok = client.put(f"/admin/users/{uid}", headers=auth(admin), json={"name": "Riya Sen", "mobile": "9811100033",
                                                                     "email": "riya@example.com", "age": 30, "gender": "Female"})
    assert ok.status_code == 200, ok.text
    db.expire_all()
    u = db.get(User, uid)
    assert (u.name, u.mobile, u.email, u.age) == ("Riya Sen", "9811100033", "riya@example.com", 30)
    taken = client.put(f"/admin/users/{other}", headers=auth(admin), json={"mobile": "9811100033"})
    assert taken.status_code == 409
    assert client.put(f"/admin/users/{uid}", headers=auth(admin), json={"name": "Riya 2"}).status_code == 422
