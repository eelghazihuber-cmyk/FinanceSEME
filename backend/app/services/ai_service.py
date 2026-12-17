import json
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from statistics import median
from typing import NamedTuple
from uuid import UUID

from google import genai
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Account, Category, Transaction
from app.schemas import AiForecast, AiForecastMonth, AiPattern, ForecastPoint
from app.services.forecast_service import ForecastService, add_months
from app.services.report_service import ReportService

# "-latest"-Namen findet die API nur unter der Version v1beta
MODEL = "gemini-flash-lite-latest"
API_VERSION = "v1beta"
TIMEOUT_SECONDS = 25
# Meldet Google 503 (Überlast), wird nach kurzer Pause ein zweites Mal gefragt, aber nur, wenn danach
# noch genug Zeit bis TIMEOUT_SECONDS bleibt (KI-Prognose braucht ca. 10 s, 503 kommt nach 1–4 s zurück)
RETRY_WAIT_SECONDS = 2
RETRY_MIN_SECONDS = 12  # so viel Zeit muss nach der Pause noch übrig sein
SYSTEM_PROMPT = (
    "Du bist das Frühwarnsystem der App FinanceSEME. Analysiere die Ausgaben kurz auf Deutsch "
    "und nenne auffällige Punkte als Warnung. Erfinde keine Zahlen."
)

# ---------- KI-Prognose (Version 2: der Code liefert Fakten, die KI analysiert selbst) ----------
FORECAST_SYSTEM_PROMPT = """Du bist ein erfahrener Finanzanalyst in der App FinanceSEME. Ziel: eine möglichst realistische \
Prognose des Kontostands und ein ehrliches Bild der finanziellen Lage.

Untersuche die Daten vollständig und offen. Suche alle Muster, Zusammenhänge zwischen Monaten und Kategorien, \
Auffälligkeiten und Risiken, die dafür wichtig sein könnten – auch solche, nach denen niemand gefragt hat. Beispiele \
wie Fixkosten, einmalige Ausgaben, Saison (z. B. Weihnachten, Urlaub) oder Veränderungen nach Ereignissen \
(z. B. Gehaltserhöhung) sind nur Beispiele, keine vollständige Liste.

Prüfe für jede Beobachtung mehrere mögliche Erklärungen und wähle die wahrscheinlichste. Die Kandidaten für \
wiederkehrende Zahlungen sind nur Hinweise; entscheide selbst, ob etwas fix, einmalig oder saisonal ist. \
Der laufende Monat ist noch nicht vorbei: Zahlungen, die sonst später im Monat kommen, können noch fehlen.

Belege jede Aussage mit den Daten und gib an, wie sicher du bist. Reichen die Daten nicht, sag das, statt zu raten. \
Erfinde keine Zahlen.

Rechne drei Szenarien für den Kontostand am Ende jedes gefragten Monats: vorsichtig, realistisch, optimistisch \
(vorsichtig <= realistisch <= optimistisch).

Antworte nur als JSON, auf Deutsch, Beträge als Zahl mit Punkt:
- "months": genau die gefragten Monate, je {"month": "YYYY-MM", "vorsichtig", "realistisch", "optimistisch"}
- "muster": höchstens 8, die wichtigsten zuerst, je {"beschreibung", "beleg" (konkrete Zahlen und Monate aus den \
Daten), "sicherheit": "hoch" | "mittel" | "niedrig"}
- "bericht": kurze Einschätzung der Lage und der Prognose, höchstens 6 Sätze
- "warnungen": nur echte Risiken, sonst eine leere Liste"""

CERTAINTY = ("hoch", "mittel", "niedrig")
MAX_PATTERNS = 8
_SCENARIO = {"type": "number"}
# Gemini muss genau in dieser Form antworten (JSON wird erzwungen und danach trotzdem geprüft)
FORECAST_SCHEMA = {
    "type": "object",
    "properties": {
        "months": {
            "type": "array",
            "minItems": 3,
            "maxItems": 3,
            "items": {
                "type": "object",
                "properties": {
                    "month": {"type": "string"},
                    "vorsichtig": _SCENARIO,
                    "realistisch": _SCENARIO,
                    "optimistisch": _SCENARIO,
                },
                "required": ["month", "vorsichtig", "realistisch", "optimistisch"],
            },
        },
        "muster": {
            "type": "array",
            "maxItems": MAX_PATTERNS,
            "items": {
                "type": "object",
                "properties": {
                    "beschreibung": {"type": "string"},
                    "beleg": {"type": "string"},
                    "sicherheit": {"type": "string", "enum": list(CERTAINTY)},
                },
                "required": ["beschreibung", "beleg", "sicherheit"],
            },
        },
        "bericht": {"type": "string"},
        "warnungen": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["months", "muster", "bericht", "warnungen"],
}
# Denkstufe von Gemini, gemessen am 17.12.2026 mit Demo-Daten (14 Monate): minimal/low ca. 4 s,
# medium 8–11 s, high ca. 20 s (zu knapp an TIMEOUT_SECONDS).
# "medium" ist die höchste Stufe, die sicher unter TIMEOUT_SECONDS bleibt.
THINKING_LEVEL = "medium"
MAX_OUTPUT_TOKENS = 8192  # zählt auch die Denk-Tokens mit

FORECAST_MONTHS = 3       # so viele Monate schätzt die KI
MAX_HISTORY_MONTHS = 24   # so viele Monate bekommt sie höchstens (der laufende zählt mit)
DETAIL_MONTHS = 12        # bei zu langem Text: nur diese letzten Monate mit Kategorien und Abschnitten
MAX_PROMPT_CHARS = 6000   # ab hier wird gekürzt (Demo mit 14 Monaten: ca. 4800, mit 24 Monaten: ca. 6900)
FEW_MONTHS = 6            # darunter: Hinweis "Wenig Daten"
CANDIDATE_MIN_MONTHS = 3  # Kandidat für Wiederkehrendes erst ab so vielen Monaten ...
CANDIDATE_MIN_SHARE = Decimal("0.75")  # ... und in mind. 75 % der Monate zwischen erstem und letztem Auftreten
MAX_CANDIDATES = 15
SIMILAR_SHARE = Decimal("0.10")  # "ähnlicher Betrag": höchstens 10 % Abweichung ...
SIMILAR_MIN = Decimal("1.00")    # ... aber mindestens 1 € Spielraum
MAX_BALANCE = Decimal("9999999999.99")  # passt noch in NUMERIC(12,2)
CENT = Decimal("0.01")
ZERO = Decimal("0")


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


# ---------- Häppchen: das Backend rechnet, ohne zu urteilen ----------
class BookingRow(NamedTuple):
    """Eine Buchung, wie sie aus der Datenbank kommt. Verlässt nie das Backend."""

    booking_date: date
    amount: Decimal  # Einnahme +, Ausgabe -
    description: str
    category: str | None


@dataclass
class CategoryStat:
    total: Decimal = ZERO      # Summe der Ausgaben (positiv)
    count: int = 0             # Anzahl Buchungen
    largest: Decimal = ZERO    # größte Einzelbuchung (positiv)


@dataclass
class MonthSnippet:
    month: date                      # immer der 1. des Monats
    income: Decimal = ZERO
    expenses: Decimal = ZERO         # positiv
    end_balance: Decimal = ZERO      # Kontostand am Monatsende (beim laufenden Monat: heute)
    min_balance: Decimal = ZERO      # tiefster Kontostand im Monat (Tagesende, Monatsanfang zählt mit)
    categories: dict[str, CategoryStat] = field(default_factory=dict)
    thirds: list[Decimal] = field(default_factory=lambda: [ZERO, ZERO, ZERO])  # Tag 1–10, 11–20, 21–Ende
    until: date | None = None        # gesetzt, wenn der Monat noch läuft

    @property
    def saldo(self) -> Decimal:
        return self.income - self.expenses


@dataclass
class RecurringCandidate:
    description: str      # höchstens 3 Wörter, Namen schon ersetzt
    income: bool          # Einnahme oder Ausgabe
    months: int           # in wie vielen Monaten
    of_months: int        # von wie vielen Monaten mit Daten
    first: date           # erster Monat
    last: date            # letzter Monat
    day_from: int
    day_to: int
    amount_from: Decimal  # positiv
    amount_to: Decimal


@dataclass
class ForecastSnippets:
    today: date
    balance: Decimal
    data_from: date                  # erste Buchung im Zeitraum
    months: list[MonthSnippet]
    candidates: list[RecurringCandidate]
    simple_forecast: list[ForecastPoint]
    target_months: list[str]         # "YYYY-MM", für diese Monate soll die KI schätzen


def first_of_month(d: date) -> date:
    return date(d.year, d.month, 1)


def history_start(today: date, first_booking: date) -> date:
    """1. Tag des ältesten Monats im Häppchen-Zeitraum (höchstens 24 Monate)."""
    earliest = add_months(first_of_month(today), -(MAX_HISTORY_MONTHS - 1))
    return max(earliest, first_of_month(first_booking))


def target_months(today: date) -> list[str]:
    """Die nächsten 3 Kalendermonate nach dem laufenden, z. B. 2027-01 bis 2027-03."""
    return [add_months(first_of_month(today), i).strftime("%Y-%m") for i in range(1, FORECAST_MONTHS + 1)]


def _third(day: int) -> int:
    return 0 if day <= 10 else 1 if day <= 20 else 2


def month_snippets(rows: list[BookingRow], today: date, start_balance: Decimal, start: date | None = None) -> list[MonthSnippet]:
    """Monatszeilen vom ersten Monat mit Daten (oder start) bis zum laufenden Monat, leere Monate mit 0.

    start_balance ist der Kontostand vor dem ersten Monat (Startsalden + ältere Buchungen).
    """
    rows = sorted((r for r in rows if r.booking_date <= today), key=lambda r: r.booking_date)
    if start is None:
        start = first_of_month(rows[0].booking_date if rows else today)
    months: list[MonthSnippet] = []
    m = start
    while m <= first_of_month(today):
        months.append(MonthSnippet(m))
        m = add_months(m, 1)
    by_month = {s.month: s for s in months}

    per_day: dict[date, Decimal] = defaultdict(lambda: ZERO)
    for r in rows:
        s = by_month.get(first_of_month(r.booking_date))
        if s is None:
            continue
        per_day[r.booking_date] += r.amount
        if r.amount > 0:
            s.income += r.amount
        elif r.amount < 0:
            spent = -r.amount
            s.expenses += spent
            s.thirds[_third(r.booking_date.day)] += spent
            stat = s.categories.setdefault(r.category or "Ohne Kategorie", CategoryStat())
            stat.total += spent
            stat.count += 1
            stat.largest = max(stat.largest, spent)

    # Kontostand Tag für Tag (wie ForecastService.history: Stand am Tagesende)
    balance = start_balance
    for s in months:
        s.min_balance = balance
        for day in sorted(d for d in per_day if first_of_month(d) == s.month):
            balance += per_day[day]
            s.min_balance = min(s.min_balance, balance)
        s.end_balance = balance
    months[-1].until = today
    return months


def _normalize(description: str) -> str:
    return " ".join(description.casefold().split())


# Wörter, die in Buchungstexten vorkommen und keine Namen sind (klein geschrieben)
_BOOKING_WORDS = {
    "gehalt", "lohn", "miete", "strom", "gas", "wasser", "heizung", "internet", "handy", "versicherung",
    "einkauf", "supermarkt", "netflix", "spotify", "amazon", "fitnessstudio", "kino", "restaurant", "ausflug",
    "urlaub", "shopping", "zalando", "billa", "spar", "hofer", "lidl", "penny", "mpreis", "dm", "bipa",
    "weihnachtsgeschenk", "geschenk", "gutschein", "tankstelle", "tanken", "öbb", "wiener", "linien", "bank",
    "kredit", "rate", "sparplan", "dauerauftrag", "lastschrift", "abo", "beitrag", "gebühr", "steuer", "zinsen",
    "rundfunk", "orf", "gis", "apotheke", "arzt", "schule", "kindergarten", "verein", "parken", "taxi",
}
_NAME_MARKERS = {"an", "von", "für", "herr", "frau", "hr", "fr"}


def safe_description(description: str) -> str:
    """Beschreibung für die KI: höchstens 3 Wörter, ohne Nummern, E-Mails und Personennamen.

    Einfache Regel: Zahlen/IBAN/E-Mail fallen weg. Sieht der Rest nach Vor- und Nachname aus (zwei bis drei
    groß geschriebene Wörter, keines davon ein typisches Buchungswort) oder steht "an/von/Herr/Frau" davor,
    wird daraus "Überweisung". Lieber einmal zu viel ersetzt als einen Namen verschickt.
    """
    words = [w.strip(".,;:()[]/-*") for w in description.split()]
    words = [w for w in words if w and "@" not in w and not any(c.isdigit() for c in w)]
    if not words:
        return "Überweisung"
    lower = [w.casefold() for w in words]
    if lower[0] in {"überweisung", "ueberweisung", "sepa"} or any(w in _NAME_MARKERS for w in lower):
        return "Überweisung"
    short = words[:3]
    looks_like_name = (
        len(short) >= 2
        and all(w.isalpha() and w[0].isupper() for w in short)
        and not any(w.casefold() in _BOOKING_WORDS for w in short)
    )
    return "Überweisung" if looks_like_name else " ".join(short)


def _clusters(rows: list[BookingRow]) -> list[list[BookingRow]]:
    """Teilt Buchungen in Gruppen mit ähnlichem Betrag (höchstens 10 %, mindestens 1 € vom kleinsten)."""
    groups: list[list[BookingRow]] = []
    for r in sorted(rows, key=lambda r: abs(r.amount)):
        if groups:
            low = abs(groups[-1][0].amount)
            if abs(r.amount) - low <= max(low * SIMILAR_SHARE, SIMILAR_MIN):
                groups[-1].append(r)
                continue
        groups.append([r])
    return groups


def recurring_candidates(rows: list[BookingRow], months_with_data: int) -> list[RecurringCandidate]:
    """Kandidaten für Wiederkehrendes: gleiche Beschreibung, ähnlicher Betrag, in mindestens 3 Monaten.

    Kein Urteil, nur Belege. Die Monate müssen zusammenhängen (mind. 75 % der Monate zwischen erstem und
    letztem Auftreten), sonst wären zufällig ähnliche Beträge (z. B. Kino in 3 verstreuten Monaten) dabei.
    Kommt eine Beschreibung meist mehrmals im Monat vor (z. B. Supermarkt), ist sie kein Kandidat.
    Ändert sich ein Betrag deutlich (z. B. Gehaltserhöhung), entstehen zwei Kandidaten.
    """
    groups: dict[tuple[str, bool], list[BookingRow]] = defaultdict(list)
    for r in rows:
        key = _normalize(r.description)
        if key and r.amount != 0:
            groups[(key, r.amount > 0)].append(r)

    found = []
    for (_, income), group in groups.items():
        per_month: dict[date, int] = defaultdict(int)
        for r in group:
            per_month[first_of_month(r.booking_date)] += 1
        if median(per_month.values()) > 1:
            continue
        for cluster in _clusters(group):
            months = sorted({first_of_month(r.booking_date) for r in cluster})
            span = (months[-1].year - months[0].year) * 12 + months[-1].month - months[0].month + 1
            if len(months) < CANDIDATE_MIN_MONTHS or len(months) < CANDIDATE_MIN_SHARE * span:
                continue
            amounts = [abs(r.amount) for r in cluster]
            days = [r.booking_date.day for r in cluster]
            latest = max(cluster, key=lambda r: r.booking_date)
            found.append(
                RecurringCandidate(
                    description=safe_description(latest.description),
                    income=income,
                    months=len(months),
                    of_months=months_with_data,
                    first=months[0],
                    last=months[-1],
                    day_from=min(days),
                    day_to=max(days),
                    amount_from=min(amounts),
                    amount_to=max(amounts),
                )
            )
    # Größte Beträge zuerst (Gehalt, Miete), damit das Wichtigste oben steht
    found.sort(key=lambda c: (-c.amount_to, c.description, c.first))
    return found[:MAX_CANDIDATES]


def _eur(value: Decimal) -> str:
    return f"{value.quantize(CENT, ROUND_HALF_UP)}"


def _label(m: MonthSnippet) -> str:
    return m.month.strftime("%Y-%m") + (f" (läuft noch, bis {m.until.isoformat()})" if m.until else "")


def _build_prompt(s: ForecastSnippets, detail_months: int | None) -> str:
    months = s.months
    detailed = months if detail_months is None else months[-detail_months:]
    lines = [
        "## 1. Kopf",
        f"Heute: {s.today.isoformat()}",
        f"Aktueller Kontostand: {_eur(s.balance)} EUR",
        f"Daten: {s.data_from.isoformat()} bis {s.today.isoformat()} ({len(months)} Monate mit Daten)",
    ]
    if len(months) < FEW_MONTHS:
        lines.append("Hinweis: Wenig Daten – Muster vorsichtig beurteilen.")
    lines.append("")

    lines.append("## 2. Pro Monat (EUR): Monat | Einnahmen | Ausgaben | Saldo | Kontostand Monatsende | tiefster Kontostand")
    for m in months:
        lines.append(
            f"{_label(m)} | {_eur(m.income)} | {_eur(m.expenses)} | {_eur(m.saldo)} | {_eur(m.end_balance)} | {_eur(m.min_balance)}"
        )
    lines.append("")

    lines.append("## 3. Ausgaben pro Monat und Kategorie (EUR): Kategorie Summe (Anzahl Buchungen, größte Einzelbuchung)")
    if len(detailed) < len(months):
        lines.append(f"Nur die letzten {len(detailed)} Monate; ältere Monate stehen nur in Abschnitt 2.")
    for m in detailed:
        parts = [
            f"{name} {_eur(c.total)} ({c.count}, max {_eur(c.largest)})"
            for name, c in sorted(m.categories.items(), key=lambda x: (-x[1].total, x[0]))
        ]
        lines.append(f"{_label(m)}: {'; '.join(parts) if parts else 'keine'}")
    lines.append("")

    lines.append("## 4. Ausgaben nach Zeitpunkt im Monat (EUR): Monat | Tag 1–10 | Tag 11–20 | Tag 21–Ende")
    for m in detailed:
        lines.append(f"{_label(m)} | " + " | ".join(_eur(t) for t in m.thirds))
    lines.append("")

    lines.append(
        f"## 5. Kandidaten für wiederkehrende Zahlungen (gleiche Beschreibung, ähnlicher Betrag, in mind. "
        f"{CANDIDATE_MIN_MONTHS} Monaten) – nur Kandidaten, bitte selbst beurteilen"
    )
    if s.candidates:
        for c in s.candidates:
            kind = "Einnahme" if c.income else "Ausgabe"
            lines.append(
                f"- {c.description} ({kind}): in {c.months} von {c.of_months} Monaten "
                f"({c.first:%Y-%m} bis {c.last:%Y-%m}), Tag {c.day_from}–{c.day_to}, "
                f"Betrag von {_eur(c.amount_from)} bis {_eur(c.amount_to)}"
            )
    else:
        lines.append("- keine")
    lines.append("")

    lines.append("## 6. Formel-Prognose der App zum Vergleich (Durchschnitt der letzten 3 Monate, gleichmäßig fortgeschrieben)")
    for p in s.simple_forecast:
        lines.append(f"- {p.day.isoformat()}: {_eur(p.balance)} EUR")
    lines.append("")

    lines.append("## 7. Frage")
    lines.append(f"Wie hoch ist der Kontostand jeweils am Monatsende von {', '.join(s.target_months)}?")
    return "\n".join(lines)


def forecast_prompt(s: ForecastSnippets) -> str:
    """Die Daten als Text für Gemini. Nur Summen, keine Einzelbuchungen, keine Namen, keine E-Mails.

    Wird der Text zu lang, bekommen nur die letzten 12 Monate Kategorien und Monatsabschnitte.
    """
    text = _build_prompt(s, None)
    if len(text) > MAX_PROMPT_CHARS and len(s.months) > DETAIL_MONTHS:
        text = _build_prompt(s, DETAIL_MONTHS)
    return text


# ---------- Antwort prüfen: die KI deutet, wir kontrollieren ----------
def _no_constants(name: str):
    raise AiInvalidAnswer(f"Ungültige Zahl {name}")


def _money(value, name: str) -> Decimal:
    # bool ist in Python auch eine Zahl, darum ausdrücklich nur Decimal erlauben
    if not isinstance(value, Decimal) or not value.is_finite() or abs(value) > MAX_BALANCE:
        raise AiInvalidAnswer(f"Ungültiger Betrag {name}: {value!r}")
    return value.quantize(CENT, ROUND_HALF_UP)


def _text(value, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise AiInvalidAnswer(f"{name} fehlt")
    return value.strip()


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

    result: dict[str, AiForecastMonth] = {}
    for item in months:
        if not isinstance(item, dict):
            raise AiInvalidAnswer("Monat ist kein Objekt")
        month = item.get("month")
        if month not in expected_months or month in result:
            raise AiInvalidAnswer(f"Unerwarteter Monat: {month!r}")
        low, mid, high = (_money(item.get(k), k) for k in ("vorsichtig", "realistisch", "optimistisch"))
        if not low <= mid <= high:
            raise AiInvalidAnswer(f"Szenarien in falscher Reihenfolge ({month})")
        result[month] = AiForecastMonth(month=month, vorsichtig=low, realistisch=mid, optimistisch=high)

    muster = data.get("muster")
    if not isinstance(muster, list) or len(muster) > MAX_PATTERNS:
        raise AiInvalidAnswer(f"Muster müssen eine Liste mit höchstens {MAX_PATTERNS} Einträgen sein")
    patterns = []
    for p in muster:
        if not isinstance(p, dict):
            raise AiInvalidAnswer("Muster ist kein Objekt")
        certainty = p.get("sicherheit")
        if certainty not in CERTAINTY:
            raise AiInvalidAnswer(f"Ungültige Sicherheit: {certainty!r}")
        patterns.append(
            AiPattern(beschreibung=_text(p.get("beschreibung"), "Beschreibung"), beleg=_text(p.get("beleg"), "Beleg"), sicherheit=certainty)
        )

    bericht = _text(data.get("bericht"), "Bericht")
    warnungen = data.get("warnungen")
    if not isinstance(warnungen, list) or not all(isinstance(w, str) for w in warnungen):
        raise AiInvalidAnswer("Warnungen müssen eine Liste von Texten sein")

    return AiForecast(
        months=[result[m] for m in expected_months],
        muster=patterns,
        bericht=bericht,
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
        """Holt die Buchungen des Nutzers (höchstens 24 Monate) und fasst sie zu Häppchen zusammen."""
        today = today or date.today()
        mine = Account.user_id == user_id
        first_booking = self.db.scalar(
            select(func.min(Transaction.booking_date)).join(Account).where(mine, Transaction.booking_date <= today)
        )
        if first_booking is None:
            raise AiNoData()
        start = history_start(today, first_booking)
        rows = [
            BookingRow(*r)
            for r in self.db.execute(
                select(Transaction.booking_date, Transaction.amount, Transaction.description, Category.name)
                .join(Account)
                .outerjoin(Category, Transaction.category_id == Category.id)
                .where(mine, Transaction.booking_date.between(start, today))
            ).all()
        ]
        # Kontostand vor dem Zeitraum: Startsalden + alle älteren Buchungen
        opening = self.db.scalar(select(func.coalesce(func.sum(Account.opening_balance), 0)).where(mine))
        older = self.db.scalar(
            select(func.coalesce(func.sum(Transaction.amount), 0)).join(Account).where(mine, Transaction.booking_date < start)
        )
        months = month_snippets(rows, today, Decimal(opening) + Decimal(older), start)
        forecast = ForecastService(self.db)
        return ForecastSnippets(
            today=today,
            balance=forecast.history(user_id, today)[-1].balance,
            data_from=min(r.booking_date for r in rows),
            months=months,
            candidates=recurring_candidates(rows, len(months)),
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
    def _ask_gemini_forecast(prompt: str, thinking_level: str = THINKING_LEVEL) -> str:
        client = AiService._client()
        interaction = client.interactions.create(
            model=MODEL,
            system_instruction=FORECAST_SYSTEM_PROMPT,
            input=prompt,
            # JSON erzwingen: Gemini darf nur in der Form von FORECAST_SCHEMA antworten
            response_mime_type="application/json",
            response_format={"type": "text", "mime_type": "application/json", "schema": FORECAST_SCHEMA},
            generation_config={"max_output_tokens": MAX_OUTPUT_TOKENS, "thinking_level": thinking_level},
        )
        return (interaction.output_text or "").strip()


def _is_overloaded(error: Exception) -> bool:
    """503 von Google: "model is currently experiencing high demand" (beide Fehlerarten des SDK)."""
    return 503 in (getattr(error, "status_code", None), getattr(error, "code", None))


def _with_retry(fn, deadline: float, *args):
    """Ruft fn auf; bei 503 nach RETRY_WAIT_SECONDS genau ein zweiter Versuch, wenn die Zeit noch reicht."""
    try:
        return fn(*args)
    except Exception as e:
        if not _is_overloaded(e) or deadline - time.monotonic() < RETRY_WAIT_SECONDS + RETRY_MIN_SECONDS:
            raise
    time.sleep(RETRY_WAIT_SECONDS)
    return fn(*args)


def _with_timeout(fn, *args):
    """Führt einen Gemini-Aufruf aus (mit zweitem Versuch bei 503) und gibt nach TIMEOUT_SECONDS auf (AiTimeout)."""
    future = _executor.submit(_with_retry, fn, time.monotonic() + TIMEOUT_SECONDS, *args)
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
