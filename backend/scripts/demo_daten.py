"""Demo-Daten für die KI-Prognose: 14 Monate realistische Buchungen für einen Test-Nutzer.

Legt für den Nutzer ein Konto "Demo-Girokonto" mit Startsaldo an, dazu die fehlenden Kategorien
und Buchungen der letzten 14 Monate bis heute: Gehalt (mit Gehaltserhöhung +10 % vor 3 Monaten,
danach mehr Freizeitausgaben), Miete, Netflix, Fitnessstudio, Lebensmittel, Freizeit (mit Urlaub
im August) und Weihnachtsgeschenke in jedem Dezember. 14 Monate, damit der Dezember des Vorjahres
dabei ist und die KI eine Saison erkennen kann.

Nur auf ausdrückliche Anweisung ausführen! Es schreibt in die Datenbank aus backend/.env.

    cd backend
    .venv\\Scripts\\activate
    python -m scripts.demo_daten --user-id <UUID des Test-Nutzers>          # anlegen
    python -m scripts.demo_daten --user-id <UUID des Test-Nutzers> --reset  # Demo-Konto neu anlegen

Die UUID steht in Supabase unter Authentication -> Users.
"""

import argparse
import random
from datetime import date
from decimal import Decimal
from uuid import UUID

DEMO_ACCOUNT = "Demo-Girokonto"
OPENING_BALANCE = Decimal("1200.00")
HISTORY_MONTHS = 14
SALARY = Decimal("2350.00")
SALARY_RAISED = Decimal("2590.00")  # +10 %, ab 3 Monate vor dem laufenden Monat
RAISE_MONTHS_AGO = 3

CATEGORIES = {
    "Gehalt": "#1d7350",
    "Wohnen": "#14402e",
    "Abos": "#5b8c73",
    "Lebensmittel": "#e0a526",
    "Freizeit": "#a9c7b6",
    "Geschenke": "#c9492e",
}


def _add_months(d: date, n: int) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    return date(d.year + y, m + 1, 1)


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
        raised = m >= raise_from
        add(m.replace(day=1), SALARY_RAISED if raised else SALARY, "Gehalt", "Gehalt")
        add(m.replace(day=3), "-850.00", "Miete", "Wohnen")
        add(m.replace(day=5), "-29.90", "Fitnessstudio", "Freizeit")
        add(m.replace(day=12), "-13.99", "Netflix", "Abos")

        # Lebensmittel: 2 Einkäufe pro Woche, wechselnde Märkte und Beträge
        for week in range(4):
            for shop in rnd.sample(["Billa", "Spar", "Hofer", "Lidl"], 2):
                cents = rnd.randint(2500, 7500)
                add(m.replace(day=2 + week * 7 + rnd.randint(0, 5)), Decimal(-cents) / 100, f"Einkauf {shop}", "Lebensmittel")

        # Freizeit: ein paar Ausgaben pro Monat
        for what, low, high in (("Kino", 1800, 3200), ("Restaurant", 3500, 8500), ("Ausflug", 2000, 6000)):
            add(m.replace(day=rnd.randint(8, 27)), Decimal(-rnd.randint(low, high)) / 100, what, "Freizeit")
        # Nach der Gehaltserhöhung wird mehr ausgegeben: zusätzlich Restaurant und Shopping
        if raised:
            add(m.replace(day=rnd.randint(14, 24)), Decimal(-rnd.randint(6000, 9000)) / 100, "Restaurant", "Freizeit")
            add(m.replace(day=rnd.randint(8, 26)), Decimal(-rnd.randint(9000, 14000)) / 100, "Shopping Zalando", "Freizeit")
        if m.month == 8:
            add(m.replace(day=16), "-690.00", "Urlaub Kroatien", "Freizeit")

        # Weihnachtsgeschenke: nur im Dezember (jedes Jahr), mehrere größere Käufe
        if m.month == 12:
            for day, amount, what in (
                (2, "-89.90", "Weihnachtsgeschenk Buch und Spiel"),
                (6, "-149.00", "Weihnachtsgeschenk Kopfhörer"),
                (9, "-64.50", "Weihnachtsgeschenk Parfum"),
                (13, "-120.00", "Weihnachtsgeschenk Gutschein"),
                (19, "-75.00", "Weihnachtsgeschenk Pullover"),
            ):
                add(m.replace(day=day), amount, what, "Geschenke")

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
