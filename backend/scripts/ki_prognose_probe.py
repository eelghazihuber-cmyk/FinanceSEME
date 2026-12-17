"""Probelauf der KI-Prognose mit echtem Gemini-Schlüssel, aber OHNE Supabase.

Füllt eine SQLite-Datenbank im Arbeitsspeicher mit den Demo-Daten (scripts/demo_daten.py), ruft den
echten Endpunkt GET /ai/forecast auf und zeigt Zeit, gesendete Häppchen und die Antwort der KI.
Braucht GEMINI_API_KEY in backend/.env. Jeder Lauf ist ein Gemini-Aufruf (kostenloses Limit beachten).

    cd backend
    .venv\\Scripts\\activate
    python -m scripts.ki_prognose_probe                      # Denkstufe wie in der App
    python -m scripts.ki_prognose_probe --denkstufe high     # andere Denkstufe ausprobieren
"""

import argparse
import json
import time
from datetime import date

from fastapi.testclient import TestClient

from app.database import get_db
from app.deps import get_current_user
from app.main import app
from app.schemas import CurrentUser
from app.services import ai_service
from app.services.ai_service import AiService
from scripts.sqlite_demo import DEMO_USER, demo_sessionmaker


def main():
    parser = argparse.ArgumentParser(description="KI-Prognose mit Demo-Daten und echtem Gemini-Aufruf")
    parser.add_argument("--denkstufe", default=ai_service.THINKING_LEVEL, choices=["minimal", "low", "medium", "high"])
    args = parser.parse_args()

    Session = demo_sessionmaker(date.today())

    def db_override():
        with Session() as db:
            yield db

    app.dependency_overrides[get_db] = db_override
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(id=DEMO_USER)

    # Gesendete Nachricht und Rohantwort mitschreiben, der echte Aufruf bleibt unverändert
    seen = {}
    real = AiService._ask_gemini_forecast

    def recording(prompt):
        seen["prompt"] = prompt
        started = time.perf_counter()
        seen["raw"] = real(prompt, args.denkstufe)
        seen["gemini_s"] = time.perf_counter() - started
        return seen["raw"]

    AiService._ask_gemini_forecast = staticmethod(recording)

    started = time.perf_counter()
    response = TestClient(app).get("/ai/forecast")
    total = time.perf_counter() - started

    print("=== Gesendete Häppchen (Daten als Text) ===")
    print(seen.get("prompt", "(nichts gesendet)"))
    print("\n=== Rohantwort von Gemini ===")
    print(seen.get("raw", "(keine)"))
    print("\n=== Antwort des Endpunkts ===")
    print(response.status_code)
    print(json.dumps(response.json(), ensure_ascii=False, indent=2))
    print(f"\nDenkstufe {args.denkstufe}: Gemini {seen.get('gemini_s', 0):.1f} s, Endpunkt gesamt {total:.1f} s")


if __name__ == "__main__":
    main()
