# Auftrag: KI-Prognose, schlanke erste Version

Lies zuerst den KI-Plan in CLAUDE.md. Setze jetzt eine schlanke erste Version der KI-Prognose um (Teil von Stufe 1, ohne neue Tabelle, ohne Cron).

## 1. Backend

Neuer Endpunkt `GET /ai/forecast` in `routers/ai.py`, Logik in `services/ai_service.py`. Nur mit Login, 503 ohne `GEMINI_API_KEY`, Timeout 25 s und Modell wie bei `/ai/analyse`.

Häppchen (das Backend rechnet, die KI deutet), als Text in die Nachricht:
- Ausgaben pro Monat UND Kategorie der letzten 6 Monate (eine Zeile pro Monat)
- Einnahmen pro Monat
- wiederkehrende Zahlungen (gleiche Beschreibung, ähnlicher Betrag in mindestens 2 Monaten) mit Betrag
- aktueller Kontostand und die bestehende einfache Prognose (`ForecastService.project`, 3 Monate)

Keine Einzelbuchungen, keine Namen, keine E-Mails.

Anweisung an Gemini:

> Du bist das Prognose-System von FinanceSEME. Erkenne Fixkosten, einmalige Ausnahmen (z. B. Geschenke im Dezember) und Muster. Schätze den Kontostand am Ende der nächsten 3 Monate. Begründe kurz, erfinde keine Zahlen. Antworte nur als JSON: {"months":[{"month":"YYYY-MM","balance":123.45}],"bericht":"...","warnungen":["..."]}

JSON-Ausgabe erzwingen. Antwort prüfen: genau 3 Monate, gültige Zahlen, Beträge als Decimal. Ist die Antwort ungültig: Status 502 mit der Meldung "KI-Antwort ungültig". Die normale Prognose bleibt davon unberührt.

## 2. Frontend, Prognose-Seite

- Normale Prognose sofort zeigen.
- Danach automatisch (ohne Button) `/ai/forecast` laden und im selben Diagramm als zweite Linie "KI-Schätzung" zeichnen (andere Farbe, klar beschriftet).
- Darunter den Bericht und die Warnungen.
- Während des Ladens "KI rechnet …".
- Bei Fehler nur ein dezenter Hinweis, die normale Prognose bleibt.

## 3. Zwischenspeichern

Ergebnis im Browser 24 Stunden speichern (localStorage pro Nutzer), mit Link "KI neu berechnen", um das kostenlose Gemini-Limit zu schonen.

## 4. Button

Der Button "KI-Analyse" auf der Übersicht bleibt vorerst.

## 5. Tests

- Tests für den Häppchen-Aufbau und die JSON-Prüfung ohne echten KI-Aufruf.
- Dann lokal mit echtem Schlüssel und Beispieldaten testen, inklusive Weihnachtsgeschenke im Dezember.
- Mir Zeit, gesendete Häppchen und KI-Antwort zeigen.

## 6. Demo-Daten

Lege ein Skript an, das für einen Test-Nutzer 6 Monate realistische Beispieldaten einträgt (Gehalt, Miete, Netflix, Lebensmittel, Freizeit, Weihnachtsgeschenke im Dezember), damit wir die KI-Prognose in der Demo zeigen können. Nur auf meine Anweisung ausführen.

## 7. Abschluss

CHANGELOG eintragen, Stand in CLAUDE.md aktualisieren, committen und pushen.

Die Präsentation NICHT ändern, dafür kommt ein eigener Auftrag.
