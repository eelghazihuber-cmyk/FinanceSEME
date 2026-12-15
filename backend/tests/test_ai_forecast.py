"""Tests für die KI-Prognose: Häppchen-Aufbau, JSON-Prüfung und Endpunkt. Ohne echten KI-Aufruf."""

import json
from datetime import date
from decimal import Decimal
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.database import get_db
from app.deps import get_current_user
from app.main import app
from app.schemas import CurrentUser
from app.services import ai_service
from app.services.ai_service import (
    AiInvalidAnswer,
    AiService,
    BookingRow,
    find_recurring,
    forecast_prompt,
    month_snippets,
    parse_forecast_answer,
    target_months,
)
from scripts.demo_daten import demo_bookings
from scripts.sqlite_demo import DEMO_USER, demo_sessionmaker, memory_sessionmaker

TODAY = date(2026, 12, 15)
MONTHS = ["2027-01", "2027-02", "2027-03"]


def demo_rows(today=TODAY):
    return [BookingRow(b["booking_date"], b["amount"], b["description"], b["category"]) for b in demo_bookings(today)]


# ---------- Häppchen ----------
def test_zielmonate_sind_die_naechsten_drei_kalendermonate():
    assert target_months(TODAY) == MONTHS
    assert target_months(date(2027, 1, 31)) == ["2027-02", "2027-03", "2027-04"]


def test_monate_mit_einnahmen_und_ausgaben_pro_kategorie():
    months = month_snippets(demo_rows(), TODAY)
    assert [m.month for m in months] == [date(2026, m, 1) for m in range(7, 13)]
    assert all(m.income == Decimal("2350.00") for m in months)
    # nur der laufende Monat ist als "läuft noch" markiert
    assert [m.until for m in months] == [None] * 5 + [TODAY]
    december = months[-1]
    # Geschenke bis heute: 89,90 + 149,00 + 64,50 + 120,00 (das vom 19.12. liegt in der Zukunft)
    assert december.expenses["Geschenke"] == Decimal("423.40")
    assert "Geschenke" not in months[0].expenses
    assert months[1].expenses["Freizeit"] > Decimal("690")  # August mit Urlaub
    assert december.expenses["Wohnen"] == Decimal("850.00")


def test_leere_monate_werden_mit_null_aufgefuellt():
    rows = [BookingRow(date(2026, 12, 1), Decimal("100.00"), "Gehalt", "Gehalt")]
    months = month_snippets(rows, TODAY)
    assert len(months) == 6
    assert months[0].income == 0 and months[0].expenses == {}


def test_wiederkehrende_zahlungen_aus_demo_daten():
    found = {r.description: r for r in find_recurring(demo_rows())}
    assert found["Gehalt"].amount == Decimal("2350.00") and found["Gehalt"].months == 6
    assert found["Gehalt"].day == 1
    assert found["Miete"].amount == Decimal("-850.00") and found["Miete"].day == 3
    assert found["Netflix"].amount == Decimal("-13.99")
    assert "Fitnessstudio" in found
    # Supermarkt (mehrmals pro Monat) und Geschenke (nur ein Monat) sind keine Fixkosten
    assert not any(d.startswith("Einkauf") or d.startswith("Weihnachtsgeschenk") for d in found)


def test_wiederkehrend_braucht_aehnlichen_betrag_in_zwei_monaten():
    rows = [
        BookingRow(date(2026, 10, 20), Decimal("-60.00"), "Strom", None),
        BookingRow(date(2026, 11, 20), Decimal("-63.00"), "strom ", None),  # gleiche Beschreibung, 5 % mehr
        BookingRow(date(2026, 12, 20), Decimal("-150.00"), "Strom", None),  # Nachzahlung, nicht ähnlich
        BookingRow(date(2026, 11, 2), Decimal("-40.00"), "Handy", None),     # nur ein Monat
        BookingRow(date(2026, 10, 9), Decimal("-20.00"), "Kino", None),
        BookingRow(date(2026, 11, 9), Decimal("-45.00"), "Kino", None),      # Betrag zu verschieden
    ]
    found = find_recurring(rows)
    assert [(r.description, r.amount, r.months) for r in found] == [("strom", Decimal("-61.50"), 2)]


def test_mehrmals_im_monat_ist_keine_fixzahlung():
    # Supermarkt: zufällig in 2 Monaten ein ähnlicher Betrag, aber meist mehrere Einkäufe im Monat
    rows = [
        BookingRow(date(2026, 10, 3), Decimal("-40.00"), "Einkauf Spar", None),
        BookingRow(date(2026, 10, 17), Decimal("-75.00"), "Einkauf Spar", None),
        BookingRow(date(2026, 11, 5), Decimal("-41.00"), "Einkauf Spar", None),
        BookingRow(date(2026, 11, 21), Decimal("-20.00"), "Einkauf Spar", None),
    ]
    assert find_recurring(rows) == []


def test_bonus_im_selben_monat_stoert_das_gehalt_nicht():
    rows = [BookingRow(date(2026, m, 1), Decimal("2350.00"), "Gehalt", None) for m in range(7, 13)]
    rows.append(BookingRow(date(2026, 12, 1), Decimal("800.00"), "Gehalt", None))  # Weihnachtsgeld
    [salary] = find_recurring(rows)
    assert (salary.amount, salary.months) == (Decimal("2350.00"), 6)


def test_nachricht_enthaelt_nur_summen():
    Session = demo_sessionmaker(TODAY)
    with Session() as db:
        snippets = AiService(db).forecast_snippets(DEMO_USER, TODAY)
    prompt = forecast_prompt(snippets)

    assert "Heute: 2026-12-15" in prompt
    assert "Aktueller Kontostand:" in prompt
    assert "- 2026-12 (läuft noch, bis 2026-12-15): " in prompt
    assert "Geschenke 423.40" in prompt
    assert "- Gehalt: +2350.00 EUR, meist um den 1., in 6 Monaten" in prompt
    assert "- Miete: -850.00 EUR, meist um den 3., in 6 Monaten" in prompt
    assert "Einfache Prognose der App" in prompt and "- 2027-01-15:" in prompt
    assert "Gesucht: Kontostand jeweils am Monatsende für 2027-01, 2027-02, 2027-03." in prompt
    # keine Einzelbuchungen, keine Nutzer-ID
    for single in ("Weihnachtsgeschenk Kopfhörer", "Einkauf", "Urlaub Kroatien", str(DEMO_USER)):
        assert single not in prompt
    # eine Zeile pro Monat bei den Ausgaben
    assert sum(line.startswith("- 2026-") and "Summe" in line for line in prompt.splitlines()) == 6


def test_kontostand_und_einfache_prognose_kommen_aus_der_datenbank():
    Session = demo_sessionmaker(TODAY)
    with Session() as db:
        s = AiService(db).forecast_snippets(DEMO_USER, TODAY)
    expected = Decimal("1200.00") + sum(b["amount"] for b in demo_bookings(TODAY))
    assert s.balance == expected
    assert [p.day for p in s.simple_forecast] == [date(2027, 1, 15), date(2027, 2, 15), date(2027, 3, 15)]


def test_ohne_buchungen_keine_haeppchen():
    Session = memory_sessionmaker()
    with Session() as db, pytest.raises(ai_service.AiNoData):
        AiService(db).forecast_snippets(DEMO_USER, TODAY)


# ---------- JSON-Prüfung ----------
def answer(**changes):
    data = {
        "months": [
            {"month": "2027-01", "balance": 2100.5},
            {"month": "2027-02", "balance": 2650},
            {"month": "2027-03", "balance": 3204.125},
        ],
        "bericht": "  Miete und Gehalt sind fix, die Geschenke im Dezember sind eine Ausnahme. ",
        "warnungen": ["Im Dezember hohe Ausgaben für Geschenke", " "],
    }
    data.update(changes)
    return json.dumps(data)


def test_gueltige_antwort_wird_zu_decimal():
    result = parse_forecast_answer(answer(), MONTHS)
    assert [m.month for m in result.months] == MONTHS
    assert [m.balance for m in result.months] == [Decimal("2100.50"), Decimal("2650.00"), Decimal("3204.13")]
    assert all(isinstance(m.balance, Decimal) for m in result.months)
    assert result.bericht.startswith("Miete")
    assert result.warnungen == ["Im Dezember hohe Ausgaben für Geschenke"]


def test_monate_in_anderer_reihenfolge_werden_sortiert():
    months = [{"month": m, "balance": 1} for m in reversed(MONTHS)]
    assert [m.month for m in parse_forecast_answer(answer(months=months), MONTHS).months] == MONTHS


@pytest.mark.parametrize(
    "text",
    [
        "kein JSON",
        "[]",
        '```json\n{"months": []}\n```',
        answer(months=[{"month": "2027-01", "balance": 1}, {"month": "2027-02", "balance": 2}]),  # nur 2 Monate
        answer(months=[{"month": m, "balance": 1} for m in MONTHS + ["2027-04"]]),                 # 4 Monate
        answer(months=[{"month": m, "balance": 1} for m in ["2027-01", "2027-01", "2027-02"]]),   # doppelt
        answer(months=[{"month": m, "balance": 1} for m in ["2026-12", "2027-01", "2027-02"]]),   # falscher Monat
        answer(months=[{"month": m, "balance": "1200"} for m in MONTHS]),                         # Text statt Zahl
        answer(months=[{"month": m, "balance": True} for m in MONTHS]),                           # Wahrheitswert
        answer(months=[{"month": m, "balance": None} for m in MONTHS]),
        answer(months=[{"month": m, "balance": 1e15} for m in MONTHS]),                           # zu groß
        answer(months=[{"month": m} for m in MONTHS]),
        answer(bericht=""),
        answer(bericht=None),
        answer(warnungen="keine"),
        answer(warnungen=[1, 2]),
    ],
)
def test_ungueltige_antworten_werden_abgelehnt(text):
    with pytest.raises(AiInvalidAnswer):
        parse_forecast_answer(text, MONTHS)


def test_nan_und_unendlich_werden_abgelehnt():
    for bad in ("NaN", "Infinity", "-Infinity"):
        text = answer().replace("2650", bad)
        with pytest.raises(AiInvalidAnswer):
            parse_forecast_answer(text, MONTHS)


# ---------- Endpunkt (Gemini wird durch eine feste Antwort ersetzt) ----------
@pytest.fixture
def client(monkeypatch):
    Session = demo_sessionmaker(date.today())

    def db_override():
        with Session() as db:
            yield db

    app.dependency_overrides[get_db] = db_override
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(id=DEMO_USER)
    monkeypatch.setattr(settings, "gemini_api_key", "test-schluessel")
    yield TestClient(app)
    app.dependency_overrides.clear()


def fake_gemini(monkeypatch, text):
    sent = []

    def fake(prompt):
        sent.append(prompt)
        return text

    monkeypatch.setattr(AiService, "_ask_gemini_forecast", staticmethod(fake))
    return sent


def test_endpunkt_liefert_gepruefte_schaetzung(client, monkeypatch):
    months = target_months(date.today())
    sent = fake_gemini(monkeypatch, json.dumps({
        "months": [{"month": m, "balance": 1000 + i} for i, m in enumerate(months)],
        "bericht": "Test",
        "warnungen": [],
    }))
    response = client.get("/ai/forecast")
    assert response.status_code == 200
    body = response.json()
    assert [m["month"] for m in body["months"]] == months
    assert body["months"][0]["balance"] == "1000.00"
    assert body["bericht"] == "Test" and body["warnungen"] == []
    assert len(sent) == 1 and "Gesucht:" in sent[0]


def test_endpunkt_ungueltige_antwort_gibt_502(client, monkeypatch):
    fake_gemini(monkeypatch, '{"months": [], "bericht": "x", "warnungen": []}')
    response = client.get("/ai/forecast")
    assert response.status_code == 502
    assert response.json()["detail"] == "KI-Antwort ungültig"


def test_endpunkt_ohne_schluessel_gibt_503(client, monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "")
    sent = fake_gemini(monkeypatch, "{}")
    assert client.get("/ai/forecast").status_code == 503
    assert sent == []


def test_endpunkt_timeout_gibt_504(client, monkeypatch):
    def slow(prompt):
        raise ai_service.AiTimeout()

    monkeypatch.setattr(ai_service, "_with_timeout", lambda fn, *args: slow(*args))
    assert client.get("/ai/forecast").status_code == 504


def test_endpunkt_ohne_daten_gibt_422(monkeypatch):
    Session = memory_sessionmaker()

    def db_override():
        with Session() as db:
            yield db

    app.dependency_overrides[get_db] = db_override
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(id=UUID(int=1))
    monkeypatch.setattr(settings, "gemini_api_key", "test-schluessel")
    try:
        assert TestClient(app).get("/ai/forecast").status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_endpunkt_nur_mit_login():
    response = TestClient(app).get("/ai/forecast")
    assert response.status_code in (401, 403)
