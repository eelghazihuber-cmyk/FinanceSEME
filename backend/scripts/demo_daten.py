"""Demo-Daten für die KI-Prognose: 14 Monate realistische Buchungen für einen Test-Nutzer.

Legt für den Nutzer ein Konto "Demo-Girokonto" mit Startsaldo an, dazu die fehlenden Kategorien
und Buchungen der letzten 14 Monate bis heute. So gebaut, dass die Prognose-Grafik in der Demo gut lesbar ist:
- Kontostand realistisch zwischen ca. 1.000 und 4.000 €, insgesamt leicht steigend
- Gehalt am 25., vor 3 Monaten +10 % Erhöhung, danach etwas höhere Freizeitausgaben
- Miete und 3 Abos (Netflix, Spotify, Fitnessstudio) fix am Monatsanfang
- Lebensmittel und Freizeit mit mehreren Buchungen und natürlichen Schwankungen
- Urlaub im August (deutlicher Ausreißer), Weihnachtsgeschenke in beiden Dezembern
- Der Dezember drückt die Formel-Prognose (Durchschnitt der letzten 90 Tage) nach unten: Läuft die Demo im
  Dezember vor dem 25., fällt die Formel-Linie, obwohl im Januar wieder normal gespart wird.
14 Monate, damit der Dezember des Vorjahres dabei ist und die KI eine Saison erkennen kann.

Nur auf ausdrückliche Anweisung ausführen! Es schreibt in die Datenbank aus backend/.env.

    cd backend
    .venv\\Scripts\\activate
    python -m scripts.demo_daten --user-id <UUID des Test-Nutzers>          # anlegen
    python -m scripts.demo_daten --user-id <UUID des Test-Nutzers> --reset  # Demo-Konto neu anlegen

Die UUID steht in Supabase unter Authentication -> Users.
"""

import argparse
import calendar
import random
from datetime import date
from decimal import Decimal
from uuid import UUID

DEMO_ACCOUNT = "Demo-Girokonto"
OPENING_BALANCE = Decimal("3600.00")
HISTORY_MONTHS = 14
SALARY_DAY = 25
SALARY = Decimal("1850.00")
SALARY_RAISED = Decimal("2040.00")  # ca. +10 % (knapp darüber, sonst gilt es noch als "ähnlicher Betrag"), ab 3 Monate vor dem laufenden Monat
RAISE_MONTHS_AGO = 3
RENT = Decimal("950.00")
SUBSCRIPTIONS = ((2, "-13.99", "Netflix"), (3, "-10.99", "Spotify"), (4, "-29.90", "Fitnessstudio"))

CATEGORIES = {
    "Gehalt": "#1d7350",
    "Wohnen": "#14402e",
    "Abos": "#5b8c73",
    "Lebensmittel": "#e0a526",
    "Freizeit": "#a9c7b6",
    "Geschenke": "#c9492e",
}

# Weihnachtsgeschenke: (Tag, Betrag, Was). In beiden Dezembern, damit die Saison klar erkennbar ist ...
CHRISTMAS = (
    (3, "-129.90", "Weihnachtsgeschenk Kopfhörer"),
    (6, "-89.50", "Weihnachtsgeschenk Buch und Spiel"),
    (11, "-74.90", "Weihnachtsgeschenk Parfum"),
    (13, "-150.00", "Weihnachtsgeschenk Gutschein"),
    (16, "-65.00", "Weihnachtsgeschenk Pullover"),
    (20, "-59.90", "Weihnachtsgeschenk Spielzeug"),
)
# ... und nach der Gehaltserhöhung großzügiger (zusätzlich)
CHRISTMAS_EXTRA = (
    (9, "-249.00", "Weihnachtsgeschenk Uhr"),
    (15, "-319.00", "Weihnachtsgeschenk Tablet"),
)


def _add_months(d: date, n: int) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    return date(d.year + y, m + 1, 1)


def _cents(rnd: random.Random, low: int, high: int) -> Decimal:
    return Decimal(-rnd.randint(low, high)) / 100


def demo_bookings(today: date) -> list[dict]:
    """Buchungen der letzten 14 Monate bis heute (der laufende Monat zählt mit).

    Immer gleich für dasselbe Datum (fester Zufallsstartwert), damit Tests und Demo wiederholbar sind.
    Jede Buchung: {"booking_date", "amount", "description", "category"}; Ausgaben sind negativ.
    """
    rnd = random.Random(42)
    start = _add_months(date(today.year, today.month, 1), -(HISTORY_MONTHS - 1))
    raise_from = _add_months(date(today.year, today.month, 1), -RAISE_MONTHS_AGO)
    bookings: list[dict] = []

    def add(day: date, amount: str | Decimal, description: str, category: str):
        if day <= today:
            bookings.append({"booking_date": day, "amount": Decimal(amount), "description": description, "category": category})

    for i in range(HISTORY_MONTHS):
        m = _add_months(start, i)
        last_day = calendar.monthrange(m.year, m.month)[1]
        raised = m >= raise_from

        # Fix: Miete und Abos am Monatsanfang, Gehalt am 25.
        add(m.replace(day=1), -RENT, "Miete", "Wohnen")
        for day, amount, what in SUBSCRIPTIONS:
            add(m.replace(day=day), amount, what, "Abos")
        add(m.replace(day=SALARY_DAY), SALARY_RAISED if raised else SALARY, "Gehalt", "Gehalt")

        # Lebensmittel: 2–3 Einkäufe pro Woche, wechselnde Märkte; manche Monate etwas teurer
        factor = rnd.uniform(0.85, 1.15)
        day = 1
        while day <= last_day:
            shop = rnd.choice(["Billa", "Spar", "Hofer", "Lidl"])
            amount = (Decimal(rnd.randint(2200, 7600)) * Decimal(str(round(factor, 2)))).quantize(Decimal("1")) / -100
            add(m.replace(day=day), amount, f"Einkauf {shop}", "Lebensmittel")
            day += rnd.randint(2, 4)

        # Freizeit: mehrere Ausgaben pro Monat, unterschiedlich viele
        for what, low, high in (("Kino", 1200, 2800), ("Restaurant", 3500, 8000), ("Bar", 1500, 4500), ("Ausflug", 2000, 6500)):
            for _ in range(rnd.choice([1, 1, 2])):
                add(m.replace(day=rnd.randint(5, last_day)), _cents(rnd, low, high), what, "Freizeit")
        # Nach der Gehaltserhöhung etwas mehr: zusätzlich Restaurant und Shopping
        if raised:
            add(m.replace(day=rnd.randint(8, 20)), _cents(rnd, 5500, 8500), "Restaurant", "Freizeit")
            add(m.replace(day=rnd.randint(8, 26)), _cents(rnd, 6000, 11000), "Shopping Zalando", "Freizeit")

        # Urlaub im August: deutlicher Ausreißer
        if m.month == 8:
            add(m.replace(day=10), "-680.00", "Urlaub Kroatien Unterkunft", "Freizeit")
            add(m.replace(day=12), "-240.00", "Urlaub Kroatien Fähre", "Freizeit")

        # Weihnachten: Geschenke in jedem Dezember, dazu Weihnachtsmarkt
        if m.month == 12:
            for day, amount, what in CHRISTMAS + (CHRISTMAS_EXTRA if raised else ()):
                add(m.replace(day=day), amount, what, "Geschenke")
            add(m.replace(day=7), "-38.50", "Weihnachtsmarkt", "Freizeit")
            add(m.replace(day=14), "-42.00", "Weihnachtsmarkt", "Freizeit")

    return sorted(bookings, key=lambda b: b["booking_date"])


def fill_demo_data(db, user_id: UUID, today: date, reset: bool = False) -> int:
    """Trägt Demo-Konto, Kategorien und Buchungen in die Session ein (commit macht der Aufrufer)."""
    from sqlalchemy import delete, select

    from app.models import Account, AccountType, Category, Transaction

    existing = db.scalar(select(Account).where(Account.user_id == user_id, Account.name == DEMO_ACCOUNT))
    if existing and not reset:
        raise SystemExit(f'"{DEMO_ACCOUNT}" gibt es schon. Mit --reset neu anlegen.')
    if existing:
        db.execute(delete(Transaction).where(Transaction.account_id == existing.id))
        db.delete(existing)
        db.flush()

    account = Account(user_id=user_id, name=DEMO_ACCOUNT, type=AccountType.CHECKING, opening_balance=OPENING_BALANCE)
    db.add(account)

    categories = {c.name: c for c in db.scalars(select(Category).where(Category.user_id == user_id))}
    for name, color in CATEGORIES.items():
        if name not in categories:
            categories[name] = Category(user_id=user_id, name=name, color=color)
            db.add(categories[name])
    db.flush()

    bookings = demo_bookings(today)
    for b in bookings:
        db.add(
            Transaction(
                account_id=account.id,
                category_id=categories[b["category"]].id,
                booking_date=b["booking_date"],
                amount=b["amount"],
                description=b["description"],
            )
        )
    db.flush()
    return len(bookings)


def main():
    parser = argparse.ArgumentParser(description="Demo-Daten für die KI-Prognose anlegen")
    parser.add_argument("--user-id", required=True, type=UUID, help="UUID des Test-Nutzers aus Supabase")
    parser.add_argument("--reset", action="store_true", help="vorhandenes Demo-Konto samt Buchungen vorher löschen")
    args = parser.parse_args()

    # Erst hier importieren, damit demo_bookings() ohne Datenbank-Einstellungen nutzbar bleibt
    from app.database import SessionLocal

    with SessionLocal() as db:
        count = fill_demo_data(db, args.user_id, date.today(), reset=args.reset)
        db.commit()
    print(f'{count} Buchungen in "{DEMO_ACCOUNT}" angelegt (Startsaldo {OPENING_BALANCE} EUR).')


if __name__ == "__main__":
    main()
