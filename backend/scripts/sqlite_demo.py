"""SQLite-Datenbank nur im Arbeitsspeicher, mit allen Tabellen und optional den Demo-Daten.

Für Tests und lokale Probeläufe: Es wird nichts in Supabase geschrieben.
"""

import warnings
from datetime import date
from uuid import UUID

from sqlalchemy import create_engine
from sqlalchemy import exc as sa_exc
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base
from scripts.demo_daten import fill_demo_data

# SQLite speichert NUMERIC intern als Kommazahl; für Tests reicht das, darum die Warnung aus
warnings.filterwarnings("ignore", category=sa_exc.SAWarning, message=".*Decimal objects natively.*")

DEMO_USER = UUID("00000000-0000-0000-0000-0000000000d1")


def memory_sessionmaker():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, autoflush=False)


def demo_sessionmaker(today: date, user_id: UUID = DEMO_USER):
    """Wie memory_sessionmaker, aber schon mit 14 Monaten Demo-Buchungen für user_id."""
    Session = memory_sessionmaker()
    with Session() as db:
        fill_demo_data(db, user_id, today)
        db.commit()
    return Session
