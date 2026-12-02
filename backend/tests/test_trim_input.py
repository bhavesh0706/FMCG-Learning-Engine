"""Leading and trailing spaces are removed from sent text, never from secrets."""
from app.services.trim_input import trim_values


def test_trim_values_keeps_secrets_as_typed():
    body = {"name": "  Lemon ", "password": " secret ", "new_passkey": " pk ", "items": [{"label": " a "}, " b "], "n": 3}
    assert trim_values(body) == {"name": "Lemon", "password": " secret ", "new_passkey": " pk ",
                                 "items": [{"label": "a"}, "b"], "n": 3}
