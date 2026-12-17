# Changelog

Neueste Einträge oben.

## 2026-12-17 – Prognose-Seite: standardmäßig 3 Monate voraus
- Wer: Elias
- Was: "Monate voraus" auf der Prognose-Seite steht jetzt standardmäßig auf 3 statt 6 (6 und 12 bleiben wählbar). Damit sind Verlauf (3 Monate) und Prognose im Diagramm gleich breit, und Formel- und KI-Linie enden im selben Monat. Die Engpass-Warnung prüft standardmäßig ebenfalls die nächsten 3 Monate. Backend unverändert, 77 Tests grün.
- Warum: Bei 6 Monaten voraus nahm die Zukunft zwei Drittel des Diagramms ein und die Formel-Linie lief weit über die KI-Schätzung hinaus.
- Bereiche: `frontend/src/pages/Forecast.jsx`, `CHANGELOG.md`

## 2026-12-17 – Prognose-Diagramm: Zukunft besser sichtbar
- Wer: Elias
- Was: Auf der Prognose-Seite zeigt das Diagramm standardmäßig nur die letzten 3 Monate Verlauf; neue Auswahl "Verlauf zeigen: 3 Monate / 6 Monate / alles". Die x-Achse ist jetzt eine echte Zeitachse (gleich lange Zeiträume sind gleich breit, Beschriftung je Monatsanfang); vorher bekam jeder Buchungstag gleich viel Platz, darum war die Prognose mit einem Punkt pro Monat so schmal. Die y-Achse richtet sich nur nach dem sichtbaren Bereich (Verlauf, Formel, KI-Band, Puffer) mit runden Schritten. Formel-Linie ohne Punkte, nur gestrichelt; KI-Punkte bleiben. Einblend-Animation der Linien aus, damit beim Umschalten nichts neu "wächst". Mit Demo-Daten im Browser (Chrome) gerendert und geprüft. Die Übersicht nutzt dasselbe Diagramm weiter mit ganzem Verlauf, jetzt ebenfalls auf Zeitachse. Backend und KI-Analyse unverändert.
- Warum: Bei 14 Monaten Verlauf war der Zukunftsteil zu klein, um Formel und KI-Schätzung zu vergleichen.
- Bereiche: `frontend/src/components/LiquidityChart.jsx`, `frontend/src/pages/Forecast.jsx`, `CHANGELOG.md`

## 2026-12-17 – Test-Konto "Spark" aus der Demo-Datenbank entfernt
- Wer: Elias
- Was: Beim Demo-Nutzer in Supabase das Konto "Spark" (Startsaldo 3000 €) samt seinen 15 Buchungen gelöscht, darunter Testbeträge wie −400.000 € und −232.323 € vom 17.12.2026 und Buchungen ohne Beschreibung. Es hingen keine Belege oder Daueraufträge daran. Der Nutzer hat jetzt nur noch das "Demo-Girokonto" (Stand 1065,39 €). Am Code nichts geändert.
- Warum: Die Prognose rechnet alle Konten zusammen; die Testbuchungen (Summe ca. −355.000 €) und der Startsaldo von "Spark" haben die Prognose-Grafik in der Demo unlesbar gemacht.
- Bereiche: Datenbank (Supabase, nur Daten), `CHANGELOG.md`

## 2026-12-17 – Demo-Daten für eine gut lesbare Prognose-Grafik
- Wer: Elias
- Was: `scripts/demo_daten.py` neu abgestimmt (14 Monate): Startsaldo 3600 €, Kontostand bleibt zwischen ca. 1.050 und 3.950 €, leicht steigend. Gehalt am 25. (1850 €, vor 3 Monaten 2040 €, also gut +10 %; genau +10 % würde bei den Kandidaten noch als "ähnlicher Betrag" zählen und die Erhöhung verstecken), danach zusätzlich Restaurant und Shopping. Miete 950 € am 1., Netflix, Spotify, Fitnessstudio am 2.–4. Lebensmittel 2–3 Einkäufe pro Woche mit Monatsschwankung, Freizeit mit unterschiedlich vielen Buchungen. Urlaub im August (920 €), Weihnachtsgeschenke in beiden Dezembern (nach der Erhöhung großzügiger) plus Weihnachtsmarkt. Im Dezember vor dem 25. fällt dadurch die Formel-Prognose (am 17.12.: 1065 → 829 → 593 → 357 €), während die KI mit dem Dezember-Gehalt deutlich darüber liegt (realistisch 3050 / 3400 / 3800 €). Tests an die neuen Demo-Daten angepasst, neuer Test für Kontostand-Bereich und fallende Formel (77 Tests grün). Demo-Daten mit `--reset` für das Test-Konto in Supabase neu eingetragen. Am App-Code nichts geändert.
- Warum: Die Prognose-Grafik sah in der Demo nicht gut aus (Kontostand bis über 13.000 €, kein sichtbarer Unterschied zwischen Formel und KI).
- Bereiche: `backend/scripts/demo_daten.py`, `backend/tests/test_ai_forecast.py`, `CHANGELOG.md`

## 2026-12-17 – KI: zweiter Versuch bei Überlast (503)
- Wer: Elias
- Was: Meldet Google bei einem Gemini-Aufruf 503 ("high demand"), fragt das Backend nach 2 s Pause genau ein zweites Mal, aber nur, wenn danach noch mindestens 12 s bis zur 25-s-Grenze bleiben. Andere Fehler werden nicht wiederholt. Gilt für `/ai/forecast` und `/ai/analyse` (`_with_retry` in `ai_service.py`). 7 neue Tests (76 insgesamt, alle grün). Außerdem die Demo-Daten (14 Monate) per `scripts/demo_daten.py` für das Test-Konto in Supabase eingetragen.
- Warum: Am 17.12.2026 kamen rund zwei Drittel der Gemini-Aufrufe mit 503 zurück; ein 503 kommt nach 1–4 s, ein zweiter Versuch passt also meist noch in die 25 s. Probelauf mit echtem Schlüssel: gültige Antwort nach zweitem Versuch in 15,2 s gesamt.
- Bereiche: `backend/app/services/ai_service.py`, `backend/tests/test_ai_forecast.py`, `CLAUDE.md`, `CHANGELOG.md`

## 2026-12-17 – KI-Prognose Version 2: die KI analysiert selbst
- Wer: Elias
- Was: Neue Häppchen für `GET /ai/forecast`: neutrale Fakten ohne Urteile, immer gleich aufgebaut in 7 Abschnitten (Kopf mit Datenzeitraum und Hinweis "Wenig Daten" unter 6 Monaten; pro Monat Einnahmen, Ausgaben, Saldo, Kontostand Monatsende und tiefster Kontostand für bis zu 24 Monate; pro Monat und Kategorie Summe, Anzahl und größte Einzelbuchung; Ausgaben nach Tag 1–10/11–20/21–Ende; Kandidaten für Wiederkehrendes mit Belegen statt `find_recurring`; Formel-Prognose; Frage). Kandidaten: gleiche Beschreibung, ähnlicher Betrag (±10 %), in mind. 3 zusammenhängenden Monaten (mind. 75 % der Monate zwischen erstem und letztem Auftreten), Beschreibung auf 3 Wörter gekürzt, Nummern/E-Mails entfernt, Personennamen werden zu "Überweisung". Über 6000 Zeichen bekommen nur die letzten 12 Monate Kategorien und Monatsabschnitte. Neue Anweisung an Gemini (Finanzanalyst, offene Mustersuche, mehrere Erklärungen prüfen, Belege und Sicherheit, drei Szenarien). Neue Antwort: pro Monat vorsichtig/realistisch/optimistisch, bis zu 8 Muster mit Beleg und Sicherheit (hoch/mittel/niedrig), Bericht, Warnungen; geprüft (Reihenfolge der Szenarien, Belege, Sicherheit, Anzahl), sonst 502. Denkstufe von "minimal" auf "medium" erhöht. Prognose-Seite: gelbe Linie = realistisch, helles Band vorsichtig bis optimistisch, Liste "Erkannte Muster" mit Sicherheits-Etikett; Browser-Speicher mit neuem Schlüssel (`ki-prognose-v2`), damit alte Einträge nicht stören. Demo-Daten auf 14 Monate verlängert (Weihnachtsgeschenke in zwei Dezembern) und um eine Gehaltserhöhung +10 % vor 3 Monaten mit danach höheren Freizeitausgaben ergänzt. Probe-Skript mit `--denkstufe`. Tests neu geschrieben (69 Tests, alle grün). Vorheriger Stand als Git-Tag `vor-ki-v2`.
- Warum: Bisher hat der Code schon geurteilt (z. B. was eine Fixzahlung ist). Jetzt liefert er nur exakte Fakten, und die KI sucht selbst nach Mustern und Risiken, auch nach solchen, an die wir nicht gedacht haben. Gemessen mit echtem Schlüssel und Demo-Daten (17.12.2026): minimal/low ca. 4 s, medium 8–11 s, high ca. 20 s; "medium" ist die höchste Stufe mit sicherem Abstand zu 25 s. Gemini meldete an dem Tag sehr oft 503 "high demand" (Überlast bei Google).
- Bereiche: `backend/app/services/ai_service.py`, `backend/app/schemas.py`, `backend/tests/test_ai_forecast.py`, `backend/scripts/`, `frontend/src/pages/Forecast.jsx`, `frontend/src/components/LiquidityChart.jsx`, `frontend/src/lib/aiForecast.js`, `frontend/src/index.css`, `CLAUDE.md`, `docs/auftraege/`

## 2026-12-15 – KI-Prognose, erste Version
- Wer: Elias
- Was: Neuer Endpunkt `GET /ai/forecast` (nur mit Login, 503 ohne Schlüssel, 25 s Timeout, Modell wie `/ai/analyse`). Das Backend baut Häppchen: Ausgaben pro Monat und Kategorie der letzten 6 Monate, Einnahmen pro Monat, wiederkehrende Zahlungen (gleiche Beschreibung, ähnlicher Betrag ±10 % in mind. 2 Monaten, nicht mehrmals im Monat), aktueller Kontostand und die einfache Prognose. Keine Einzelbuchungen, Namen oder E-Mails. Gemini muss per JSON-Schema antworten; die Antwort wird geprüft (genau die 3 erwarteten Monate, Beträge als Decimal, kein NaN, Bericht vorhanden), sonst 502 "KI-Antwort ungültig". Ohne Buchungen 422. Prognose-Seite: normale Prognose sofort, danach automatisch die gelbe Linie "KI-Schätzung" im selben Diagramm, darunter Bericht und Warnungen, "KI rechnet …" beim Laden, bei Fehlern nur ein dezenter Hinweis. Ergebnis 24 h pro Nutzer im localStorage, Link "KI neu berechnen". Button "KI-Analyse" bleibt. Neu: 35 Tests (`backend/tests/`, pytest, SQLite im Speicher, ohne echten KI-Aufruf), Demo-Daten-Skript `scripts/demo_daten.py` (noch nicht ausgeführt) und Probelauf `scripts/ki_prognose_probe.py`. Beim Umbau gefunden und behoben: Der Gemini-Client muss in einer Variablen gehalten werden, sonst schließt er die Verbindung vor der Anfrage.
- Warum: Erster Schritt von Stufe 1 aus dem KI-Plan: Die KI ergänzt die gerade Formel-Prognose um eine Schätzung mit Begründung. Gemessen mit echtem Schlüssel und Demo-Daten: Antwort in ca. 3,5–3,8 s.
- Bereiche: `backend/app/routers/ai.py`, `backend/app/services/ai_service.py`, `backend/app/schemas.py`, `backend/tests/`, `backend/scripts/`, `backend/pytest.ini`, `backend/requirements-dev.txt`, `frontend/src/pages/Forecast.jsx`, `frontend/src/components/LiquidityChart.jsx`, `frontend/src/lib/aiForecast.js`, `frontend/src/api/client.js`, `CLAUDE.md`, `docs/auftraege/`

## 2026-12-15 – Präsentation Projektstand um KI- und Code-Folien erweitert
- Wer: Elias
- Was: Neue Datei `docs/praesentation/FinanceSEME_Projektstand_v2.pptx` (13 statt 8 Folien), das Original bleibt unverändert daneben. Neu: "Formel gegen KI" (Bild `ki-formel-vs-ki.png`) nach Folie 5, "Von der Buchung zur Prognose" (Bild `ki-datenfluss.png`) nach "So soll die KI arbeiten" und ein neuer Abschnitt "Code" mit drei Folien (Prognose-Formel aus `forecast_service.py`, Gemini-Anfrage aus `ai_service.py`, Endpunkt `/ai/analyse` aus `routers/ai.py`) vor der Live-Demo. Code-Ausschnitte sind echt und nur mit "..." gekürzt. Alle neuen Folien haben Sprechernotizen, die Code-Folien Zeile für Zeile. Seitenzahlen angepasst, alle Folien in PowerPoint gerendert und geprüft. Außerdem die Bilder in `docs/img/` und die ursprüngliche Präsentation erstmals ins Repo aufgenommen.
- Warum: Damit wir bei der Präsentation zeigen können, wie die Prognose heute rechnet, wie die KI ihre Daten bekommt und wie die Antwort in die App kommt.
- Bereiche: `docs/praesentation/`, `docs/img/`, `CHANGELOG.md`

## 2026-12-15 – Erklärgrafik zum KI-Plan
- Wer: Elias
- Was: Neue Seite `docs/ki-prognose-erklaert.html`, die den KI-Plan als Grafik erklärt. Im KI-Plan der CLAUDE.md ist sie unter "Erklärgrafik" verlinkt. Am Code, an der Datenbank und an Vercel ist nichts geändert.
- Warum: Damit man den Plan im Team und bei der Präsentation schnell verstehen und herzeigen kann.
- Bereiche: `docs/ki-prognose-erklaert.html`, `CLAUDE.md`, `CHANGELOG.md`

## 2026-12-15 – KI-Plan in CLAUDE.md ausführlich beschrieben
- Wer: Elias
- Was: Der Abschnitt "KI-Plan (später, noch nicht bauen)" in der CLAUDE.md ist durch eine vollständige Fassung ersetzt: Stand des Machbarkeitstests und Schwäche der linearen Prognose, Zielbild (automatische Linie "KI-Schätzung", KI-Bericht, Frühwarnsystem, Mustererkennung), wie die Daten zur KI kommen (nur zusammengefasste "Häppchen", Antwort als JSON, Zahlen werden geprüft), Stufe 1 für M5 (Auslöser bei neuen Daten und nächtlich per Vercel Cron, Ergebnis in der Datenbank gespeichert), optionale Stufe 2 (Lernschleife mit Vergleich Prognose gegen Wirklichkeit) und Datenschutz. Am Code, an der Datenbank und an Vercel ist nichts geändert.
- Warum: Damit das ganze Team (und Claude Code) genau weiß, wie die KI-Prognose in M5 aufgebaut werden soll.
- Bereiche: `CLAUDE.md`, `CHANGELOG.md`

## 2026-11-25 – KI-Plan in CLAUDE.md festgehalten
- Wer: Elias
- Was: Neuer Abschnitt "KI-Plan (später, noch nicht bauen)" in der CLAUDE.md. Jetzt gibt es nur den Machbarkeitstest (`/ai/analyse` per Button, `gemini-flash-lite-latest`, Analyse-Text). Für M5 geplant: eine eigene KI-Linie im Prognose-Diagramm, die ohne Knopf erscheint, und ein Frühwarnsystem, das sich bei drohenden Engpässen oder auffälligen Ausgaben von selbst meldet. Die normale Prognose bleibt reine Rechnung im Backend, die KI ergänzt sie nur. Am Code ist nichts geändert.
- Warum: Damit alle im Team (und Claude Code) wissen, wohin die KI-Funktion gehen soll, und sie nicht zu früh gebaut wird.
- Bereiche: `CLAUDE.md`, `CHANGELOG.md`

## 2026-11-25 – KI-Analyse auf gemini-flash-lite-latest umgestellt
- Wer: Elias
- Was: `GET /ai/analyse` nutzt jetzt das Modell `gemini-flash-lite-latest` mit Denken auf "minimal" (max. 400 Ausgabe-Tokens, Timeout 25 s bleibt). Die "-latest"-Namen findet die API nur unter der Version `v1beta`, darum ist die jetzt eingestellt. Gemessen mit dem echten Schlüssel: `gemini-3.8-flash` ca. 87 s, `gemini-flash-latest` ca. 153 s (kann kein "minimal"), `gemini-flash-lite-latest` 2,5 s. Der ganze Endpunkt antwortet jetzt in 4–7 s mit 200.
- Warum: Mit den anderen Modellen lief der Aufruf fast immer in das Timeout (504). Achtung: Hinter "-latest" kann Google das Modell ohne Ankündigung austauschen.
- Bereiche: `backend/app/services/ai_service.py`

## 2026-11-25 – KI-Analyse: Timeout von 25 Sekunden
- Wer: Elias
- Was: `GET /ai/analyse` wartet höchstens 25 Sekunden auf Gemini und antwortet sonst mit 504 "KI antwortet nicht rechtzeitig". Das SDK wiederholt die Anfrage nicht mehr. Denken bleibt auf "low" (die niedrigste Stufe, "minimal" lehnt `gemini-3.8-flash` mit 400 ab), max. 400 Ausgabe-Tokens. Gemessen mit dem echten Schlüssel: DB-Abfrage ca. 1,1 s (Verbindung ca. 1 s, Abfrage 0,07 s, schon eine einzige Abfrage mit GROUP BY, darum nicht geändert), Gemini ca. 87 s.
- Warum: Der KI-Aufruf hat über 1,5 Minuten gedauert. Langsam ist Gemini, nicht die Datenbank. Mit `gemini-3.8-flash` endet der Aufruf deshalb im Moment meistens mit 504.
- Bereiche: `backend/app/services/ai_service.py`, `backend/app/routers/ai.py`

## 2026-11-25 – KI-Test von Claude auf Google Gemini umgestellt
- Wer: Elias
- Was: Die KI-Analyse (`GET /ai/analyse`) nutzt jetzt Google Gemini (Modell `gemini-3.8-flash`, kostenlose Stufe) statt Claude. Paket `google-genai` statt `anthropic`, Einstellung `gemini_api_key` (Env `GEMINI_API_KEY`) statt `anthropic_api_key`. Max. 400 Ausgabe-Tokens, Denken auf "low", weil Gemini die Denk-Tokens mitzählt. Systemprompt, Endpunkt, 503 ohne Schlüssel und der Button bleiben gleich. Fehler beim KI-Dienst werden geloggt und mit 502 beantwortet.
- Warum: Gemini hat eine kostenlose Stufe, das passt besser zum Schulprojekt. Achtung: In der kostenlosen Stufe darf Google die Eingaben zur Verbesserung seiner Produkte verwenden.
- Bereiche: `backend/app/services/ai_service.py`, `backend/app/routers/ai.py`, `backend/app/config.py`, `backend/requirements.txt`, `backend/.env.example`, `frontend/src/pages/Dashboard.jsx`

## 2026-11-25 – Erster KI-Test (Frühwarnung)
- Wer: Elias
- Was: Neuer Endpunkt `GET /ai/analyse` (nur mit Login). Er summiert die Ausgaben der letzten 3 Monate pro Kategorie und lässt sie von Claude (Modell `claude-haiku-5-5`, max. 400 Tokens) kurz auf Deutsch bewerten. Ohne `ANTHROPIC_API_KEY` in der `.env` antwortet er mit 503 "KI nicht eingerichtet". Auf der Übersicht gibt es einen Button "KI-Analyse", der den Text anzeigt. Paket `anthropic` in `requirements.txt`.
- Warum: Machbarkeitstest, ob eine KI-Frühwarnung zu den Ausgaben sinnvoll funktioniert. Noch nicht voll ausgebaut.
- Bereiche: `backend/app/services/ai_service.py`, `backend/app/routers/ai.py`, `backend/app/config.py`, `backend/app/main.py`, `backend/requirements.txt`, `backend/.env.example`, `frontend/src/pages/Dashboard.jsx`, `frontend/src/api/client.js`

## 2026-11-20 – Lokale Umgebung eingerichtet und Hosting-Anleitung
- Wer: Elias
- Was: Lokale Entwicklungsumgebung eingerichtet (Python 3.13, Node.js 24, `.venv`, `npm install`, `.env`-Dateien aus den Vorlagen angelegt, aber nicht committet). Mit `alembic upgrade head` die Tabellen in der Supabase-Datenbank angelegt. Backend und Frontend laufen lokal. Neue Anleitung `docs/HOSTING.md` mit Diagrammen zu Supabase, Vercel, Login-Ablauf und allen Umgebungsvariablen. Ordner `docs/bilder/` mit Liste der noch fehlenden Screenshots.
- Warum: Damit alle im Team die App lokal starten können und nachvollziehbar ist, wie das Hosting eingerichtet ist.
- Bereiche: `docs/HOSTING.md`, `docs/bilder/`, `README.md`, Supabase-Datenbank (Migration `0001_erste_tabellen`)

## 2026-11-19 – Changelog eingeführt
- Wer: Elias
- Was: CHANGELOG.md angelegt und die bisherigen Stände eingetragen. In der CLAUDE.md steht jetzt die Regel, dass jede committete Änderung hier eingetragen wird.
- Warum: Damit alle im Team sehen, wer wann was geändert hat und warum.
- Bereiche: `CHANGELOG.md`, `CLAUDE.md`

## 2026-11-19 – Machbarkeitsstudie
- Wer: Elias
- Was: Login, Konten, Kategorien, Buchungen, Monatsauswertung und einfache Prognose (Durchschnitt der letzten 3 Monate) funktionieren. Projekt auf GitHub hochgeladen.
- Warum: Zeigen, dass die geplante Lösung technisch machbar ist.
- Bereiche: `backend/app/`, `frontend/src/`

## 2026-11-12 – Umstellung auf Supabase
- Wer: Elias
- Was: Login und Datenbank laufen jetzt über Supabase. Die eigene users-Tabelle wurde entfernt. Alembic mit der ersten Migration eingerichtet. Docker entfernt, Projekt für Vercel vorbereitet.
- Warum: Weniger eigener Code für Login und Datenbank, einfacheres Hosting ohne eigenen Server.
- Bereiche: `backend/app/`, `backend/alembic/`, `backend/vercel.json`, `frontend/src/lib/supabase.js`, `frontend/vercel.json`

## 2026-10-08 – Erstes Code-Gerüst
- Wer: Elias
- Was: Grundaufbau für Backend (FastAPI) und Frontend (React + Vite) angelegt. Alle Klassen und Endpunkte sind da, aber noch ohne Funktion.
- Warum: Gemeinsame Grundlage, damit das Team die Aufgaben aufteilen und parallel arbeiten kann.
- Bereiche: `backend/`, `frontend/`
