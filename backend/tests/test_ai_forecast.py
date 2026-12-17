"""Tests für die KI-Prognose (Version 2): Häppchen-Aufbau, JSON-Prüfung und Endpunkt. Ohne echten KI-Aufruf."""

import json
from datetime import date
from decimal import Decimal
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

import scripts.demo_daten as demo_daten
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
    forecast_prompt,
    month_snippets,
    parse_forecast_answer,
    recurring_candidates,
    safe_description,
    target_months,
)
from scripts.demo_daten import demo_bookings
from scripts.sqlite_demo import DEMO_USER, demo_sessionmaker, memory_sessionmaker

TODAY = date(2026, 12, 15)
MONTHS = ["2027-01", "2027-02", "2027-03"]


def demo_rows(today=TODAY):
    return [BookingRow(b["booking_date"], b["amount"], b["description"], b["category"]) for b in demo_bookings(today)]


def demo_prompt(today=TODAY):
    Session = demo_sessionmaker(today)
    with Session() as db:
        return forecast_prompt(AiService(db).forecast_snippets(DEMO_USER, today))


def section(prompt, number):
    """Text eines Abschnitts "## n." bis zum nächsten."""
    start = prompt.index(f"## {number}.")
    end = prompt.find("\n## ", start + 1)
    return prompt[start : end if end != -1 else None]


# ---------- Demo-Daten ----------
def test_demo_daten_haben_weihnachten_und_gehaltserhoehung():
    rows = demo_rows()
    assert min(r.booking_date for r in rows) == date(2025, 11, 1)  # 14 Monate
    salaries = {r.booking_date: r.amount for r in rows if r.description == "Gehalt"}
    assert salaries[date(2026, 8, 25)] == Decimal("1850.00")
    assert salaries[date(2026, 9, 25)] == Decimal("2040.00")  # ca. +10 % ab vor 3 Monaten, am 25.
    assert date(2026, 12, 25) not in salaries  # liegt noch in der Zukunft
    gift_months = {(r.booking_date.year, r.booking_date.month) for r in rows if r.category == "Geschenke"}
    assert gift_months == {(2025, 12), (2026, 12)}
    # Miete und Abos am Monatsanfang
    assert {r.booking_date.day for r in rows if r.category in ("Wohnen", "Abos")} == {1, 2, 3, 4}


def test_demo_kontostand_realistisch_und_formel_faellt_im_dezember():
    Session = demo_sessionmaker(TODAY)
    with Session() as db:
        s = AiService(db).forecast_snippets(DEMO_USER, TODAY)
    # Kontostand bleibt realistisch: ca. 1.000 bis 4.000 €
    assert min(m.min_balance for m in s.months) >= 1000
    assert max(m.end_balance for m in s.months) <= 4000
    # leicht steigend: Ende November höher als ein Jahr davor
    assert s.months[-2].end_balance > s.months[0].end_balance
    # Der Dezember drückt die Formel nach unten: die Linie fällt Monat für Monat
    balances = [s.balance] + [p.balance for p in s.simple_forecast]
    assert balances == sorted(balances, reverse=True) and balances[-1] < balances[0] - 500


# ---------- Häppchen ----------
def test_zielmonate_sind_die_naechsten_drei_kalendermonate():
    assert target_months(TODAY) == MONTHS
    assert target_months(date(2027, 1, 31)) == ["2027-02", "2027-03", "2027-04"]


def test_monatszeilen_mit_saldo_und_kontostaenden():
    rows = [
        BookingRow(date(2026, 10, 1), Decimal("2000.00"), "Gehalt", "Gehalt"),
        BookingRow(date(2026, 10, 3), Decimal("-900.00"), "Miete", "Wohnen"),
        BookingRow(date(2026, 10, 28), Decimal("-1500.00"), "Laptop", "Technik"),
        # November leer, Dezember läuft noch
        BookingRow(date(2026, 12, 2), Decimal("-50.00"), "Einkauf", "Lebensmittel"),
        BookingRow(date(2026, 12, 20), Decimal("-999.00"), "Zukunft", None),  # nach heute: zählt nicht
    ]
    oct_, nov, dec = month_snippets(rows, TODAY, Decimal("100.00"))
    assert (oct_.income, oct_.expenses, oct_.saldo) == (Decimal("2000.00"), Decimal("2400.00"), Decimal("-400.00"))
    assert oct_.end_balance == Decimal("-300.00")
    assert oct_.min_balance == Decimal("-300.00")
    assert (nov.income, nov.expenses, nov.end_balance, nov.min_balance) == (0, 0, Decimal("-300.00"), Decimal("-300.00"))
    assert dec.end_balance == Decimal("-350.00") and dec.until == TODAY
    assert oct_.until is None and nov.until is None


def test_tiefster_kontostand_mitten_im_monat():
    rows = [
        BookingRow(date(2026, 12, 3), Decimal("-800.00"), "Miete", "Wohnen"),
        BookingRow(date(2026, 12, 10), Decimal("1000.00"), "Gehalt", "Gehalt"),
    ]
    [dec] = month_snippets(rows, TODAY, Decimal("500.00"))
    assert dec.min_balance == Decimal("-300.00") and dec.end_balance == Decimal("700.00")


def test_kategorien_mit_anzahl_und_groesster_buchung():
    dec = month_snippets(demo_rows(), TODAY, Decimal("0"))[-1]
    gifts = dec.categories["Geschenke"]
    # Geschenke bis heute: 129,90 + 89,50 + 249,00 + 74,90 + 150,00 + 319,00 (16. und 20.12. liegen in der Zukunft)
    assert (gifts.total, gifts.count, gifts.largest) == (Decimal("1012.30"), 6, Decimal("319.00"))
    assert dec.categories["Wohnen"].count == 1

    prompt = demo_prompt()
    assert "Geschenke 1012.30 (6, max 319.00)" in section(prompt, 3)
    # eine Zeile pro Monat in der Kategorie-Tabelle
    assert sum(line.startswith(("2025-", "2026-")) for line in section(prompt, 3).splitlines()) == 14


def test_ausgaben_in_drei_monatsabschnitten():
    rows = [
        BookingRow(date(2026, 11, 1), Decimal("-10.00"), "a", None),
        BookingRow(date(2026, 11, 10), Decimal("-20.00"), "b", None),
        BookingRow(date(2026, 11, 11), Decimal("-30.00"), "c", None),
        BookingRow(date(2026, 11, 20), Decimal("-40.00"), "d", None),
        BookingRow(date(2026, 11, 21), Decimal("-50.00"), "e", None),
        BookingRow(date(2026, 11, 30), Decimal("-60.00"), "f", None),
        BookingRow(date(2026, 11, 15), Decimal("500.00"), "Einnahme zählt nicht", None),
    ]
    nov = month_snippets(rows, TODAY, Decimal("0"))[0]
    assert nov.thirds == [Decimal("30.00"), Decimal("70.00"), Decimal("110.00")]
    assert "2026-11 | 30.00 | 70.00 | 110.00" in section(demo_prompt_from(rows), 4)


def demo_prompt_from(rows, today=TODAY):
    months = month_snippets(rows, today, Decimal("0"))
    return forecast_prompt(
        ai_service.ForecastSnippets(
            today=today,
            balance=months[-1].end_balance,
            data_from=min(r.booking_date for r in rows),
            months=months,
            candidates=recurring_candidates(rows, len(months)),
            simple_forecast=[],
            target_months=target_months(today),
        )
    )


def test_kandidaten_erst_ab_drei_monaten():
    rows = [BookingRow(date(2026, m, 20), Decimal("-60.00"), "Strom", None) for m in (10, 11)]
    assert recurring_candidates(rows, 3) == []
    rows.append(BookingRow(date(2026, 12, 18), Decimal("-63.00"), "strom ", None))  # 5 % mehr
    [c] = recurring_candidates(rows, 3)
    assert (c.description, c.income, c.months, c.of_months) == ("strom", False, 3, 3)
    assert (c.day_from, c.day_to, c.amount_from, c.amount_to) == (18, 20, Decimal("60.00"), Decimal("63.00"))


def test_kandidaten_aus_demo_daten_mit_belegen():
    candidates = section(demo_prompt(), 5)
    assert "nur Kandidaten, bitte selbst beurteilen" in candidates
    assert "- Miete (Ausgabe): in 14 von 14 Monaten (2025-11 bis 2026-12), Tag 1–1, Betrag von 950.00 bis 950.00" in candidates
    assert "- Spotify (Ausgabe): in 14 von 14 Monaten" in candidates
    # Gehaltserhöhung: zwei Kandidaten statt einem Urteil
    assert "- Gehalt (Einnahme): in 10 von 14 Monaten (2025-11 bis 2026-08), Tag 25–25" in candidates
    assert "- Gehalt (Einnahme): in 3 von 14 Monaten (2026-09 bis 2026-11), Tag 25–25" in candidates
    # Supermarkt (mehrmals im Monat) und Geschenke (selten) sind keine Kandidaten
    assert "Einkauf" not in candidates and "Weihnachtsgeschenk" not in candidates


def test_verstreute_aehnliche_betraege_sind_keine_kandidaten():
    rows = [BookingRow(date(2026, m, 9), Decimal(a), "Kino", None) for m, a in ((1, "-20.00"), (5, "-20.50"), (11, "-21.00"))]
    rows += [BookingRow(date(2026, m, 9), Decimal("-40.00"), "Kino", None) for m in (2, 3, 4, 6, 7, 8, 9, 10, 12)]
    assert all(c.amount_to != Decimal("21.00") for c in recurring_candidates(rows, 12))


def test_mehrmals_im_monat_ist_kein_kandidat():
    rows = [BookingRow(date(2026, m, d), Decimal("-40.00"), "Einkauf Spar", None) for m in (9, 10, 11) for d in (3, 17)]
    assert recurring_candidates(rows, 3) == []


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Miete", "Miete"),
        ("Einkauf Spar Wien 1010", "Einkauf Spar Wien"),
        ("Netflix Abo Monat Dezember", "Netflix Abo Monat"),
        ("Max Mustermann", "Überweisung"),
        ("Anna Maria Huber", "Überweisung"),
        ("Überweisung an Lisa", "Überweisung"),
        ("Taschengeld von Oma", "Überweisung"),
        ("Dauerauftrag Herr Gruber", "Überweisung"),
        ("max@example.com Rückzahlung", "Rückzahlung"),
        ("AT611904300234573201", "Überweisung"),
        ("Gehalt Firma", "Gehalt Firma"),
    ],
)
def test_beschreibung_gekuerzt_und_ohne_namen(text, expected):
    assert safe_description(text) == expected


def test_namen_werden_nicht_mitgeschickt():
    rows = [BookingRow(date(2026, m, 15), Decimal("-200.00"), "Max Mustermann", None) for m in (9, 10, 11, 12)]
    rows += [BookingRow(date(2026, m, 5), Decimal("-15.00"), "Überweisung an lisa.huber@mail.at", None) for m in (9, 10, 11)]
    prompt = demo_prompt_from(rows)
    assert "- Überweisung (Ausgabe): in 4 von 4 Monaten" in prompt
    for secret in ("Max", "Mustermann", "lisa", "mail.at", "@"):
        assert secret not in prompt


def test_nachricht_aufbau_und_nur_summen():
    prompt = demo_prompt()
    headings = [line for line in prompt.splitlines() if line.startswith("## ")]
    assert [h[:5] for h in headings] == ["## 1.", "## 2.", "## 3.", "## 4.", "## 5.", "## 6.", "## 7."]
    assert "Heute: 2026-12-15" in prompt
    assert "Daten: 2025-11-01 bis 2026-12-15 (14 Monate mit Daten)" in prompt
    assert "Wenig Daten" not in prompt
    assert "2026-12 (läuft noch, bis 2026-12-15) | 0.00 |" in section(prompt, 2)  # Gehalt kommt erst am 25.
    assert "- 2027-01-15:" in section(prompt, 6)
    assert "Monatsende von 2027-01, 2027-02, 2027-03?" in section(prompt, 7)
    # keine Einzelbuchungen, keine Nutzer-ID
    for single in ("Weihnachtsgeschenk Kopfhörer", "Einkauf", "Urlaub Kroatien", "Zalando", str(DEMO_USER)):
        assert single not in prompt


def test_hinweis_bei_wenig_daten():
    rows = [BookingRow(date(2026, m, 1), Decimal("100.00"), "Gehalt", "Gehalt") for m in (10, 11, 12)]
    assert "Hinweis: Wenig Daten – Muster vorsichtig beurteilen." in demo_prompt_from(rows)


def test_bei_vielen_monaten_wird_gekuerzt(monkeypatch):
    monkeypatch.setattr(demo_daten, "HISTORY_MONTHS", 30)
    prompt = demo_prompt()
    # höchstens 24 Monate, alle mit Monatszeile
    assert "(24 Monate mit Daten)" in prompt
    assert "\n2025-01 | " in section(prompt, 2) and "2024-12" not in prompt
    # Kategorien und Abschnitte nur noch für die letzten 12 Monate
    assert "Nur die letzten 12 Monate" in section(prompt, 3)
    assert "2025-12:" not in section(prompt, 3) and "2026-01:" in section(prompt, 3)
    assert "\n2025-12 | " not in section(prompt, 4) and "\n2026-01 | " in section(prompt, 4)
    assert len(prompt) <= ai_service.MAX_PROMPT_CHARS


def test_kontostand_und_einfache_prognose_kommen_aus_der_datenbank():
    Session = demo_sessionmaker(TODAY)
    with Session() as db:
        s = AiService(db).forecast_snippets(DEMO_USER, TODAY)
    expected = demo_daten.OPENING_BALANCE + sum(b["amount"] for b in demo_bookings(TODAY))
    assert s.balance == expected == s.months[-1].end_balance
    # Startsaldo minus alles bis zum ersten Gehalt am 25.
    first_month = [b["amount"] for b in demo_bookings(TODAY) if b["booking_date"] < date(2025, 11, 25)]
    assert s.months[0].min_balance == demo_daten.OPENING_BALANCE + sum(first_month)
    assert [p.day for p in s.simple_forecast] == [date(2027, 1, 15), date(2027, 2, 15), date(2027, 3, 15)]


def test_kontostand_beruecksichtigt_buchungen_vor_dem_zeitraum(monkeypatch):
    monkeypatch.setattr(demo_daten, "HISTORY_MONTHS", 30)
    Session = demo_sessionmaker(TODAY)
    with Session() as db:
        s = AiService(db).forecast_snippets(DEMO_USER, TODAY)
    assert len(s.months) == 24
    assert s.months[-1].end_balance == s.balance


def test_ohne_buchungen_keine_haeppchen():
    Session = memory_sessionmaker()
    with Session() as db, pytest.raises(ai_service.AiNoData):
        AiService(db).forecast_snippets(DEMO_USER, TODAY)


# ---------- JSON-Prüfung ----------
def month(m, low=1000, mid=1100.5, high=1200):
    return {"month": m, "vorsichtig": low, "realistisch": mid, "optimistisch": high}


def pattern(**changes):
    p = {"beschreibung": "Miete ist fix", "beleg": "850.00 in 14 von 14 Monaten", "sicherheit": "hoch"}
    p.update(changes)
    return p


def answer(**changes):
    data = {
        "months": [month("2027-01"), month("2027-02", 900, 2650, 2700), month("2027-03", 3000, 3204.125, 3300)],
        "muster": [pattern(), pattern(beschreibung="Geschenke im Dezember", beleg="498.40 (2025-12)", sicherheit="mittel")],
        "bericht": "  Miete und Gehalt sind fix, die Geschenke im Dezember sind saisonal. ",
        "warnungen": ["Im Dezember hohe Ausgaben für Geschenke", " "],
    }
    data.update(changes)
    return json.dumps(data)


def test_gueltige_antwort_wird_zu_decimal():
    result = parse_forecast_answer(answer(), MONTHS)
    assert [m.month for m in result.months] == MONTHS
    assert [m.realistisch for m in result.months] == [Decimal("1100.50"), Decimal("2650.00"), Decimal("3204.13")]
    assert result.months[1].vorsichtig == Decimal("900.00") and result.months[1].optimistisch == Decimal("2700.00")
    assert all(isinstance(m.vorsichtig, Decimal) for m in result.months)
    assert [p.sicherheit for p in result.muster] == ["hoch", "mittel"]
    assert result.bericht.startswith("Miete")
    assert result.warnungen == ["Im Dezember hohe Ausgaben für Geschenke"]


def test_monate_in_anderer_reihenfolge_werden_sortiert():
    months = [month(m) for m in reversed(MONTHS)]
    assert [m.month for m in parse_forecast_answer(answer(months=months), MONTHS).months] == MONTHS


def test_gleiche_szenarien_und_keine_muster_sind_erlaubt():
    result = parse_forecast_answer(answer(months=[month(m, 5, 5, 5) for m in MONTHS], muster=[]), MONTHS)
    assert result.muster == [] and result.months[0].vorsichtig == result.months[0].optimistisch


@pytest.mark.parametrize(
    "text",
    [
        "kein JSON",
        "[]",
        '```json\n{"months": []}\n```',
        answer(months=[month("2027-01"), month("2027-02")]),                    # nur 2 Monate
        answer(months=[month(m) for m in MONTHS + ["2027-04"]]),                # 4 Monate
        answer(months=[month(m) for m in ["2027-01", "2027-01", "2027-02"]]),   # doppelt
        answer(months=[month(m) for m in ["2026-12", "2027-01", "2027-02"]]),   # falscher Monat
        answer(months=[month(m, mid="1100") for m in MONTHS]),                  # Text statt Zahl
        answer(months=[month(m, mid=True) for m in MONTHS]),                    # Wahrheitswert
        answer(months=[month(m, low=None) for m in MONTHS]),
        answer(months=[month(m, 1, 2, 1e15) for m in MONTHS]),                  # zu groß
        answer(months=[{"month": m, "balance": 1} for m in MONTHS]),            # altes Format
        # Szenarien in falscher Reihenfolge
        answer(months=[month("2027-01", 1200, 1100, 1000), month("2027-02"), month("2027-03")]),
        answer(months=[month("2027-01", 1000, 1300, 1200), month("2027-02"), month("2027-03")]),
        answer(months=[month("2027-01", 1100, 1000, 1200), month("2027-02"), month("2027-03")]),
        # Muster: fehlender Beleg, ungültige Sicherheit, zu viele
        answer(muster=[pattern(beleg="")]),
        answer(muster=[pattern(beleg="   ")]),
        answer(muster=[{"beschreibung": "Miete ist fix", "sicherheit": "hoch"}]),
        answer(muster=[pattern(beschreibung="")]),
        answer(muster=[pattern(sicherheit="sehr hoch")]),
        answer(muster=[pattern(sicherheit="Hoch")]),
        answer(muster=[pattern(sicherheit=None)]),
        answer(muster=[pattern() for _ in range(9)]),
        answer(muster="keine"),
        answer(muster=["Miete ist fix"]),
        answer(muster=None),
        answer(bericht=""),
        answer(bericht=None),
        answer(warnungen="keine"),
        answer(warnungen=[1, 2]),
    ],
)
def test_ungueltige_antworten_werden_abgelehnt(text):
    with pytest.raises(AiInvalidAnswer):
        parse_forecast_answer(text, MONTHS)


def test_acht_muster_sind_erlaubt():
    assert len(parse_forecast_answer(answer(muster=[pattern() for _ in range(8)]), MONTHS).muster) == 8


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
        "months": [month(m, 900 + i, 1000 + i, 1100 + i) for i, m in enumerate(months)],
        "muster": [pattern()],
        "bericht": "Test",
        "warnungen": [],
    }))
    response = client.get("/ai/forecast")
    assert response.status_code == 200
    body = response.json()
    assert [m["month"] for m in body["months"]] == months
    assert body["months"][0] == {"month": months[0], "vorsichtig": "900.00", "realistisch": "1000.00", "optimistisch": "1100.00"}
    assert body["muster"] == [pattern()]
    assert body["bericht"] == "Test" and body["warnungen"] == []
    assert len(sent) == 1 and "## 7. Frage" in sent[0]


def test_endpunkt_ungueltige_antwort_gibt_502(client, monkeypatch):
    fake_gemini(monkeypatch, '{"months": [], "muster": [], "bericht": "x", "warnungen": []}')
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


# ---------- Zweiter Versuch bei 503 (Überlast bei Google) ----------
class Overloaded(Exception):
    status_code = 503


class Forbidden(Exception):
    status_code = 403


@pytest.fixture
def no_wait(monkeypatch):
    monkeypatch.setattr(ai_service, "RETRY_WAIT_SECONDS", 0)


def flaky(*errors, result="ok"):
    """Wirft der Reihe nach die angegebenen Fehler, danach kommt result. Zählt die Aufrufe."""
    calls = []

    def fn(prompt):
        calls.append(prompt)
        if len(calls) <= len(errors):
            raise errors[len(calls) - 1]
        return result

    return fn, calls


def test_bei_503_wird_ein_zweites_mal_gefragt(no_wait):
    fn, calls = flaky(Overloaded())
    assert ai_service._with_timeout(fn, "p") == "ok"
    assert calls == ["p", "p"]


def test_auch_der_code_503_des_sdk_zaehlt(no_wait):
    error = Exception("Server error")
    error.code = 503
    fn, calls = flaky(error)
    assert ai_service._with_timeout(fn, "p") == "ok" and len(calls) == 2


def test_hoechstens_zwei_versuche(no_wait):
    fn, calls = flaky(Overloaded(), Overloaded())
    with pytest.raises(Overloaded):
        ai_service._with_timeout(fn, "p")
    assert len(calls) == 2


def test_andere_fehler_werden_nicht_wiederholt(no_wait):
    fn, calls = flaky(Forbidden())
    with pytest.raises(Forbidden):
        ai_service._with_timeout(fn, "p")
    assert len(calls) == 1


def test_kein_zweiter_versuch_wenn_die_zeit_nicht_reicht(no_wait, monkeypatch):
    # Nur noch 10 s übrig, ein zweiter Versuch braucht aber mindestens RETRY_MIN_SECONDS (12 s)
    monkeypatch.setattr(ai_service, "TIMEOUT_SECONDS", 10)
    fn, calls = flaky(Overloaded())
    with pytest.raises(Overloaded):
        ai_service._with_timeout(fn, "p")
    assert len(calls) == 1


def test_zweiter_versuch_bleibt_unter_25_sekunden():
    assert ai_service.RETRY_WAIT_SECONDS + ai_service.RETRY_MIN_SECONDS < ai_service.TIMEOUT_SECONDS


def test_endpunkt_bei_503_mit_zweitem_versuch(client, monkeypatch, no_wait):
    months = target_months(date.today())
    good = json.dumps({"months": [month(m) for m in months], "muster": [], "bericht": "Test", "warnungen": []})
    fn, calls = flaky(Overloaded(), result=good)
    monkeypatch.setattr(AiService, "_ask_gemini_forecast", staticmethod(fn))
    response = client.get("/ai/forecast")
    assert response.status_code == 200 and len(calls) == 2
