import json
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from statistics import median
from typing import NamedTuple
from uuid import UUID

from google import genai
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Account, Category, Transaction
from app.schemas import AiForecast, AiForecastMonth, ForecastPoint
from app.services.forecast_service import ForecastService, add_months
from app.services.report_service import ReportService

# "-latest"-Namen findet die API nur unter der Version v1beta
MODEL = "gemini-flash-lite-latest"
API_VERSION = "v1beta"
TIMEOUT_SECONDS = 25
SYSTEM_PROMPT = (
    "Du bist das Frühwarnsystem der App FinanceSEME. Analysiere die Ausgaben kurz auf Deutsch "
    "und nenne auffällige Punkte als Warnung. Erfinde keine Zahlen."
)

# ---------- KI-Prognose ----------
FORECAST_SYSTEM_PROMPT = (
    "Du bist das Prognose-System von FinanceSEME. Erkenne Fixkosten, einmalige Ausnahmen "
    "(z. B. Geschenke im Dezember) und Muster. Schätze den Kontostand am Ende der nächsten 3 Monate. "
    "Begründe kurz, erfinde keine Zahlen. Antworte nur als JSON: "
    '{"months":[{"month":"YYYY-MM","balance":123.45}],"bericht":"...","warnungen":["..."]}'
)
# Gemini muss genau in dieser Form antworten (JSON wird erzwungen, 3 Monate sind Pflicht)
FORECAST_SCHEMA = {
    "type": "object",
    "properties": {
        "months": {
            "type": "array",
            "minItems": 3,
            "maxItems": 3,
            "items": {
                "type": "object",
                "properties": {"month": {"type": "string"}, "balance": {"type": "number"}},
                "required": ["month", "balance"],
            },
        },
        "bericht": {"type": "string"},
        "warnungen": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["months", "bericht", "warnungen"],
}
FORECAST_MONTHS = 3      # so viele Monate schätzt die KI
HISTORY_MONTHS = 6       # so viele Monate bekommt sie als Häppchen (der laufende zählt mit)
SIMILAR_SHARE = Decimal("0.10")  # "ähnlicher Betrag": höchstens 10 % Abweichung ...
SIMILAR_MIN = Decimal("1.00")    # ... aber mindestens 1 € Spielraum
MAX_BALANCE = Decimal("9999999999.99")  # passt noch in NUMERIC(12,2)
CENT = Decimal("0.01")


class AiTimeout(Exception):
    """Gemini hat nicht innerhalb von TIMEOUT_SECONDS geantwortet."""


class AiInvalidAnswer(Exception):
    """Gemini hat geantwortet, aber nicht im verlangten Format."""


class AiNoData(Exception):
    """Ohne Buchungen gibt es nichts, was die KI deuten könnte."""


# Eigene Threads für die Gemini-Aufrufe, damit wir nach TIMEOUT_SECONDS aufgeben können
_executor = ThreadPoolExecutor(max_workers=4)


def three_months_ago(today: date) -> date:
    """Gleicher Tag vor 3 Monaten (bei kurzen Monaten der letzte gültige Tag)."""
    month = today.month - 3
    year = today.year
    if month < 1:
        month += 12
        year -= 1
    for day in (today.day, 30, 29, 28):
        try:
            return date(year, month, day)
        except ValueError:
            continue
    raise ValueError("Ungültiges Datum")


# ---------- Häppchen: das Backend rechnet ----------
class BookingRow(NamedTuple):
    """Eine Buchung, wie sie aus der Datenbank kommt. Verlässt nie das Backend."""

    booking_date: date
    amount: Decimal  # Einnahme +, Ausgabe -
    description: str
    category: str | None


@dataclass
class MonthSnippet:
    month: date                      # immer der 1. des Monats
    income: Decimal
    expenses: dict[str, Decimal]     # Kategorie -> Summe der Ausgaben (positiv)
    until: date | None = None        # gesetzt, wenn der Monat noch läuft


@dataclass
class RecurringSnippet:
    description: str
    amount: Decimal                  # typischer Betrag, Einnahme +, Ausgabe -
    months: int                      # in wie vielen Monaten gefunden
    day: int                         # üblicher Tag im Monat


@dataclass
class ForecastSnippets:
    today: date
    balance: Decimal
    months: list[MonthSnippet]
    recurring: list[RecurringSnippet]
    simple_forecast: list[ForecastPoint]
    target_months: list[str]         # "YYYY-MM", für diese Monate soll die KI schätzen


def first_of_month(d: date) -> date:
    return date(d.year, d.month, 1)


def history_start(today: date) -> date:
    """1. Tag des ältesten Monats im Häppchen-Zeitraum."""
    return add_months(first_of_month(today), -(HISTORY_MONTHS - 1))


def target_months(today: date) -> list[str]:
    """Die nächsten 3 Kalendermonate nach dem laufenden, z. B. 2027-01 bis 2027-03."""
    return [add_months(first_of_month(today), i).strftime("%Y-%m") for i in range(1, FORECAST_MONTHS + 1)]


def month_snippets(rows: list[BookingRow], today: date) -> list[MonthSnippet]:
    """Einnahmen und Ausgaben pro Kategorie für jeden der letzten 6 Monate (auch leere Monate)."""
    start = history_start(today)
    months = {add_months(start, i): MonthSnippet(add_months(start, i), Decimal("0"), {}) for i in range(HISTORY_MONTHS)}
    for row in rows:
        snippet = months.get(first_of_month(row.booking_date))
        if snippet is None or row.booking_date > today:
            continue
        if row.amount > 0:
            snippet.income += row.amount
        elif row.amount < 0:
            name = row.category or "Ohne Kategorie"
            snippet.expenses[name] = snippet.expenses.get(name, Decimal("0")) - row.amount
    months[first_of_month(today)].until = today
    return list(months.values())


def _normalize(description: str) -> str:
    return " ".join(description.casefold().split())


def find_recurring(rows: list[BookingRow]) -> list[RecurringSnippet]:
    """Wiederkehrende Zahlungen: gleiche Beschreibung und ähnlicher Betrag in mindestens 2 Monaten.

    Ähnlich heißt höchstens 10 % (mindestens 1 €) Abweichung vom typischen Betrag. Kommt die
    Beschreibung meist mehrmals im Monat vor, ist es eher ein Einkauf (z. B. Supermarkt) als eine
    Fixzahlung und zählt nicht. Einnahmen und Ausgaben werden getrennt betrachtet.
    """
    groups: dict[tuple[str, bool], list[BookingRow]] = defaultdict(list)
    for row in rows:
        key = _normalize(row.description)
        if key and row.amount != 0:
            groups[(key, row.amount > 0)].append(row)

    found = []
    for group in groups.values():
        all_per_month: dict[date, int] = defaultdict(int)
        for r in group:
            all_per_month[first_of_month(r.booking_date)] += 1
        if median(all_per_month.values()) > 1:
            continue
        typical = Decimal(median(r.amount for r in group))
        tolerance = max(abs(typical) * SIMILAR_SHARE, SIMILAR_MIN)
        similar = [r for r in group if abs(r.amount - typical) <= tolerance]
        per_month: dict[date, int] = defaultdict(int)
        for r in similar:
            per_month[first_of_month(r.booking_date)] += 1
        if len(per_month) < 2 or max(per_month.values()) > 1:
            continue
        latest = max(similar, key=lambda r: r.booking_date)
        found.append(
            RecurringSnippet(
                description=latest.description.strip()[:40],
                amount=Decimal(median(r.amount for r in similar)).quantize(CENT, ROUND_HALF_UP),
                months=len(per_month),
                day=int(median(r.booking_date.day for r in similar)),
            )
        )
    # Größte Beträge zuerst (Gehalt, Miete), damit das Wichtigste oben steht
    return sorted(found, key=lambda r: (-abs(r.amount), r.description))


def _eur(value: Decimal) -> str:
    return f"{value.quantize(CENT, ROUND_HALF_UP)}"


def forecast_prompt(s: ForecastSnippets) -> str:
    """Die Daten als Text für Gemini. Nur Summen, keine Einzelbuchungen, keine Namen, keine E-Mails."""
    lines = [f"Heute: {s.today.isoformat()}", f"Aktueller Kontostand: {_eur(s.balance)} EUR", ""]

    lines.append(f"Ausgaben pro Monat und Kategorie der letzten {HISTORY_MONTHS} Monate (EUR):")
    for m in s.months:
        label = m.month.strftime("%Y-%m") + (f" (läuft noch, bis {m.until.isoformat()})" if m.until else "")
        parts = [f"{name} {_eur(total)}" for name, total in sorted(m.expenses.items(), key=lambda x: -x[1])]
        total = sum(m.expenses.values(), Decimal("0"))
        lines.append(f"- {label}: {', '.join(parts) if parts else 'keine'} | Summe {_eur(total)}")
    lines.append("")

    lines.append("Einnahmen pro Monat (EUR):")
    for m in s.months:
        label = m.month.strftime("%Y-%m") + (" (läuft noch)" if m.until else "")
        lines.append(f"- {label}: {_eur(m.income)}")
    lines.append("")

    lines.append("Wiederkehrende Zahlungen (gleiche Beschreibung, ähnlicher Betrag in mind. 2 Monaten):")
    if s.recurring:
        for r in s.recurring:
            sign = "+" if r.amount > 0 else ""
            lines.append(f"- {r.description}: {sign}{_eur(r.amount)} EUR, meist um den {r.day}., in {r.months} Monaten")
    else:
        lines.append("- keine erkannt")
    lines.append("")

    lines.append("Einfache Prognose der App (Durchschnitt der letzten 3 Monate, gleichmäßig fortgeschrieben):")
    for p in s.simple_forecast:
        lines.append(f"- {p.day.isoformat()}: {_eur(p.balance)} EUR")
    lines.append("")

    lines.append(f"Gesucht: Kontostand jeweils am Monatsende für {', '.join(s.target_months)}.")
    lines.append("Warnungen nur bei echten Risiken, sonst eine leere Liste.")
    return "\n".join(lines)


# ---------- Antwort prüfen: die KI deutet, wir kontrollieren ----------
def _no_constants(name: str):
    raise AiInvalidAnswer(f"Ungültige Zahl {name}")


def parse_forecast_answer(text: str, expected_months: list[str]) -> AiForecast:
    """Prüft die JSON-Antwort von Gemini. Wirft AiInvalidAnswer, wenn irgendetwas nicht passt."""
    try:
        # Zahlen gleich als Decimal einlesen, nie als float; NaN/Infinity ablehnen
        data = json.loads(text, parse_float=Decimal, parse_int=Decimal, parse_constant=_no_constants)
    except (ValueError, TypeError) as e:
        raise AiInvalidAnswer("Kein gültiges JSON") from e

    if not isinstance(data, dict):
        raise AiInvalidAnswer("JSON ist kein Objekt")
    months = data.get("months")
    if not isinstance(months, list) or len(months) != len(expected_months):
        raise AiInvalidAnswer(f"Es müssen genau {len(expected_months)} Monate sein")

    result = {}
    for item in months:
        if not isinstance(item, dict):
            raise AiInvalidAnswer("Monat ist kein Objekt")
        month, balance = item.get("month"), item.get("balance")
        if month not in expected_months or month in result:
            raise AiInvalidAnswer(f"Unerwarteter Monat: {month!r}")
        # bool ist in Python auch eine Zahl, darum ausdrücklich nur Decimal erlauben
        if not isinstance(balance, Decimal) or not balance.is_finite() or abs(balance) > MAX_BALANCE:
            raise AiInvalidAnswer(f"Ungültiger Kontostand: {balance!r}")
        result[month] = balance.quantize(CENT, ROUND_HALF_UP)

    bericht = data.get("bericht")
    if not isinstance(bericht, str) or not bericht.strip():
        raise AiInvalidAnswer("Bericht fehlt")
    warnungen = data.get("warnungen")
    if not isinstance(warnungen, list) or not all(isinstance(w, str) for w in warnungen):
        raise AiInvalidAnswer("Warnungen müssen eine Liste von Texten sein")

    return AiForecast(
        months=[AiForecastMonth(month=m, balance=result[m]) for m in expected_months],
        bericht=bericht.strip(),
        warnungen=[w.strip() for w in warnungen if w.strip()],
    )


class AiService:
    """KI-Funktionen mit Google Gemini: Analyse (Machbarkeitstest) und Prognose."""

    def __init__(self, db: Session):
        self.db = db

    def analyse(self, user_id: UUID) -> str:
        today = date.today()
        date_from = three_months_ago(today)
        categories = ReportService(self.db).by_category(user_id, date_from, today)

        if not categories:
            return "In den letzten 3 Monaten gibt es keine Ausgaben, die man analysieren könnte."

        lines = "\n".join(f"- {c.category_name}: {c.total} EUR" for c in categories)
        prompt = f"Meine Ausgaben pro Kategorie vom {date_from} bis {today}:\n{lines}"
        return _with_timeout(self._ask_gemini, prompt)

    # ---------- KI-Prognose ----------
    def forecast_snippets(self, user_id: UUID, today: date | None = None) -> ForecastSnippets:
        """Holt die Buchungen des Nutzers und fasst sie zu Häppchen zusammen."""
        today = today or date.today()
        rows = [
            BookingRow(*r)
            for r in self.db.execute(
                select(Transaction.booking_date, Transaction.amount, Transaction.description, Category.name)
                .join(Account)
                .outerjoin(Category, Transaction.category_id == Category.id)
                .where(Account.user_id == user_id, Transaction.booking_date.between(history_start(today), today))
            ).all()
        ]
        if not rows:
            raise AiNoData()
        forecast = ForecastService(self.db)
        return ForecastSnippets(
            today=today,
            balance=forecast.history(user_id, today)[-1].balance,
            months=month_snippets(rows, today),
            recurring=find_recurring(rows),
            simple_forecast=forecast.project(user_id, FORECAST_MONTHS, today),
            target_months=target_months(today),
        )

    def forecast(self, user_id: UUID, today: date | None = None) -> AiForecast:
        snippets = self.forecast_snippets(user_id, today)
        answer = _with_timeout(self._ask_gemini_forecast, forecast_prompt(snippets))
        return parse_forecast_answer(answer, snippets.target_months)

    # ---------- Gemini ----------
    @staticmethod
    def _client() -> genai.Client:
        return genai.Client(
            api_key=settings.gemini_api_key,
            # Keine Wiederholungen, sonst würde ein Hänger mehrfach gewartet
            http_options={
                "api_version": API_VERSION,
                "timeout": TIMEOUT_SECONDS * 1000,
                "retry_options": {"attempts": 1},
            },
        )

    @staticmethod
    def _ask_gemini(prompt: str) -> str:
        # Client in einer Variablen halten: sonst wird er sofort aufgeräumt und schließt die Verbindung
        client = AiService._client()
        interaction = client.interactions.create(
            model=MODEL,
            system_instruction=SYSTEM_PROMPT,
            input=prompt,
            generation_config={
                # Zählt auch die Denk-Tokens mit, darum so wenig Denken wie möglich
                "max_output_tokens": 400,
                "thinking_level": "minimal",
            },
        )
        return (interaction.output_text or "").strip()

    @staticmethod
    def _ask_gemini_forecast(prompt: str) -> str:
        client = AiService._client()
        interaction = client.interactions.create(
            model=MODEL,
            system_instruction=FORECAST_SYSTEM_PROMPT,
            input=prompt,
            # JSON erzwingen: Gemini darf nur in der Form von FORECAST_SCHEMA antworten
            response_mime_type="application/json",
            response_format={"type": "text", "mime_type": "application/json", "schema": FORECAST_SCHEMA},
            generation_config={
                # Bericht + Warnungen brauchen mehr Platz als die kurze Analyse
                "max_output_tokens": 1024,
                "thinking_level": "minimal",
            },
        )
        return (interaction.output_text or "").strip()


def _with_timeout(fn, *args):
    """Führt einen Gemini-Aufruf aus und gibt nach TIMEOUT_SECONDS auf (AiTimeout)."""
    future = _executor.submit(fn, *args)
    try:
        return future.result(timeout=TIMEOUT_SECONDS)
    except FutureTimeout:
        future.cancel()
        raise AiTimeout()
    except Exception as e:
        # Greift das HTTP-Timeout des SDK zuerst, kommt z. B. httpx.ReadTimeout
        if "timeout" in type(e).__name__.lower():
            raise AiTimeout() from e
        raise
