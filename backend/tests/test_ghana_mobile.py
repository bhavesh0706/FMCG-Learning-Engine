import pytest

from conftest import auth, make_user

from app.services.phone import ghana_mobile


@pytest.mark.parametrize("typed", ["0241234567", "024 123 4567", "+233 24 123 4567", "+233241234567", "00233 24 123 4567", "241234567"])
def test_ghana_formats_are_stored_the_same_way(typed):
    assert ghana_mobile(typed) == "+233 24 123 4567"


@pytest.mark.parametrize("typed", ["9876543210", "12345", "+91 98765 43210", "0024123456", "+233 024 123 4567"])
def test_other_numbers_are_refused(typed):
    with pytest.raises(ValueError):
        ghana_mobile(typed)


def test_the_consumer_mobile_must_be_a_ghana_number(client, db):
    person = make_user(db)
    base = {"name": "Kofi Mensah", "location": "Accra", "consent_given": True}
    bad = client.post("/surveys/respondents", headers=auth(person), json={**base, "mobile": "9876543210"})
    assert bad.status_code == 422 and "Ghana mobile number" in bad.text
    ok = client.post("/surveys/respondents", headers=auth(person), json={**base, "mobile": "024 123 4567"})
    assert ok.status_code in (200, 201) and ok.json()["mobile"] == "+233 24 123 4567"
    assert client.post("/surveys/respondents", headers=auth(person), json=base).status_code in (200, 201), "still optional"
