# FinanceSEME – Hinweise für Claude Code

Gruppenprojekt (HTL): Web-App zur Finanzverwaltung mit Auswertung und Liquiditätsprognose.
Abgabe: 15.04.2027. Antworte auf Deutsch, einfach und kurz.

## Stack
- Frontend: React 18 + Vite, Diagramme mit Recharts (`frontend/`)
- Backend: Python, FastAPI, SQLAlchemy 2, Pydantic (`backend/app/`)
- Datenbank + Login: Supabase (PostgreSQL, Region Frankfurt). Login läuft im Frontend über Supabase,
  das Backend prüft nur das Token (`app/services/auth_service.py`, `app/deps.py`).
- Migrationen: Alembic (`backend/alembic/`)
- Hosting: Vercel, zwei Projekte (Root `backend` und Root `frontend`), siehe README

## Aufbau Backend
- `routers/` nimmt Anfragen an und prüft sie, keine Rechenlogik
- `services/` macht die Arbeit (Import, Auswertung, Prognose)
- `models.py` Tabellen, `schemas.py` Ein-/Ausgabeformate
- Jede Abfrage filtert auf den eingeloggten Nutzer (`user.id`), fremde Daten → 404

## Regeln
- Geldbeträge immer `Decimal` / `NUMERIC(12,2)`, nie `float`
- Tabellen nur über Alembic ändern: `alembic revision --autogenerate -m "..."`, prüfen, `alembic upgrade head`
- Neue Tabellen in der Migration mit `ENABLE ROW LEVEL SECURITY` sperren
- `.env` nie committen; ins Frontend nur den öffentlichen Supabase-Schlüssel
- Noch nicht gebaute Endpunkte rufen `todo()` auf (Antwort 501)
- Bei jeder Änderung, die committet wird, oben in der `CHANGELOG.md` einen Eintrag ergänzen (Datum, Wer, Was, Warum, Bereiche)
- Commit-Nachrichten auf Deutsch und so, dass man versteht, was geändert wurde

## Befehle
- Backend: `cd backend`, `.venv\Scripts\activate`, `uvicorn app.main:app --reload` (Doku: http://localhost:8000/docs)
- Frontend: `cd frontend`, `npm run dev` (http://localhost:5173)
- Tests (Backend): einmalig `pip install -r requirements-dev.txt`, dann `pytest` (ohne echten KI-Aufruf, SQLite im Speicher)
- KI-Prognose probieren ohne Supabase: `python -m scripts.ki_prognose_probe` (echter Gemini-Aufruf mit Demo-Daten)
- Demo-Daten in die echte Datenbank: `python -m scripts.demo_daten --user-id <UUID>` – nur auf ausdrückliche Anweisung

## Stand (15.12.2026)
Fertig: Login, Konten, Kategorien, Buchungen, Monatsauswertung, einfache Prognose (Durchschnitt 3 Monate),
KI-Analyse per Button auf der Übersicht, erste Version der KI-Prognose (`GET /ai/forecast`, zweite Linie
"KI-Schätzung" auf der Prognose-Seite, 24 h im Browser zwischengespeichert), Tests für die KI-Prognose.

## Meilensteine
| | Inhalt | Plan |
|---|---|---|
| M1 | Gerüst und Datenbank (Supabase, Alembic, Aufgaben verteilt) | 20.11.2026 |
| M2 | Login und Buchungen | 18.12.2026 |
| M3 | CSV-Import mit automatischer Kategorisierung | 29.01.2027 |
| M4 | Dashboard und Budgets mit Ampel | 26.02.2027 |
| M5 | Prognose mit Fixkosten und Szenarien | 02.04.2027 |
| M6 | Tests, Doku, Abgabe | 15.04.2027 |

## KI-Plan (später, noch nicht bauen)

### Jetzt (Machbarkeitstest, fertig)
- Button "KI-Analyse" auf der Übersicht ruft GET /ai/analyse auf.
- Backend schickt die Ausgaben der letzten 3 Monate pro Kategorie als Text an Google Gemini (gemini-flash-lite-latest, kostenlose Stufe), Gemini antwortet mit einem kurzen Analyse-Text.
- Die normale Prognose ist noch eine lineare Formel: Summe der letzten 3 Monate / 3, gleichmäßig fortgeschrieben. Problem: Ausreißer wie Weihnachtsgeschenke werden mitgezogen, die Linie ist immer gerade.
- Erste Version der KI-Prognose (15.12.2026, Teil von Stufe 1): `GET /ai/forecast` schickt Häppchen (Ausgaben pro Monat und Kategorie der letzten 6 Monate, Einnahmen pro Monat, wiederkehrende Zahlungen, Kontostand, einfache Prognose) an Gemini, erzwingt JSON und prüft die Antwort (genau 3 Monate, Decimal, sonst 502 "KI-Antwort ungültig"). Die Prognose-Seite lädt sie automatisch und merkt sie 24 h im Browser. Noch offen aus Stufe 1: Ergebnis in der Datenbank speichern, Auslöser bei neuen Buchungen, nächtlicher Cron.

### Zielbild
- Kein KI-Button mehr. Auf der Prognose-Seite erscheint automatisch eine zweite Linie "KI-Schätzung" neben der normalen Prognose, darüber oder darunter ein kurzer KI-Bericht (Erklärung und Frühwarnungen).
- Die KI erkennt Muster: Fixkosten (Miete, Abos, Gehalt), Ausnahmen (z. B. Geschenke im Dezember), Saison (Weihnachten, Urlaub), Trends und Verhalten nach Ereignissen (z. B. nach Gehaltserhöhung steigen die Ausgaben stärker, nach Silvester oder Geburtstag wird weniger ausgegeben). Daraus wird eine Kurve statt einer Geraden.
- Frühwarnsystem: Wenn die KI-Linie unter einen Puffer fällt oder Ausgaben auffällig steigen, erscheint die Warnung von selbst.

### Wie die Daten zur KI kommen
- Die KI hat keinen Zugriff auf die Datenbank und kein Gedächtnis. Das Backend holt die Daten und schickt sie bei jedem Aufruf mit.
- Keine Einzelbuchungen, keine Namen oder E-Mails an die KI. Das Backend bereitet "Häppchen" auf: Summen pro Monat und Kategorie, erkannte wiederkehrende Zahlungen mit Termin, aktueller Kontostand, erkannte Ereignisse (z. B. Gehalt +10 %). Ältere Monate stärker zusammengefasst.
- Der Code rechnet die Fakten exakt, die KI deutet sie. Die KI soll jedes Muster mit Daten begründen und nichts erfinden. Ihre Zahlen werden vor dem Anzeigen geprüft.
- Die Anfrage besteht aus fester Anweisung (Systemprompt) + Daten als Text + Einstellungen; die Antwort kommt als JSON (Punkte für die Linie + Bericht).

### Stufe 1 (Pflicht für M5)
- Auslöser ohne Button: (1) sofort, wenn neue Daten kommen (neue Buchung, CSV-Import); (2) regelmäßig, z. B. jede Nacht per Vercel Cron.
- Das Ergebnis (KI-Linie, Bericht, Warnungen) wird in der Datenbank gespeichert. Die Prognose-Seite liest nur das gespeicherte Ergebnis, dadurch sofort da und das kostenlose Gemini-Limit wird geschont.
- Fällt die KI aus, bleibt die normale Prognose sichtbar.

### Stufe 2 (optional, nur wenn Zeit bleibt): Lernschleife
- Jede KI-Prognose wird mit Datum gespeichert. Der nächtliche Job vergleicht fällige Prognosen mit dem echten Kontostand und speichert den Fehler.
- Erkannte Muster kommen in eine eigene Tabelle; bestätigte bekommen mehr Gewicht, widerlegte werden entfernt.
- Bei jeder neuen Prognose bekommt die KI die gespeicherten Muster und das Feedback zu ihren früheren Prognosen mit.
- Auf der Prognose-Seite eine Kurve "Prognose gegen Wirklichkeit" mit Trefferquote.
- Gemini selbst lernt nicht; das "Gedächtnis" ist unsere Datenbank. Je länger jemand die App nutzt, desto mehr Muster sind erkennbar. Ein eigenes ML-Modell (Zeitreihen) wäre eine spätere Erweiterung.

### Datenschutz
- An Google gehen nur zusammengefasste Summen. In der kostenlosen Gemini-Stufe darf Google die Eingaben zur Verbesserung nutzen; in der Doku erwähnen und zum Herzeigen Beispieldaten verwenden.

### Erklärgrafik
- [docs/ki-prognose-erklaert.html](docs/ki-prognose-erklaert.html): erklärt als Grafik, wie die KI aus Buchungen eine Prognose macht (Anweisung + Daten, Formel gegen KI-Schätzung). Im Browser öffnen.
