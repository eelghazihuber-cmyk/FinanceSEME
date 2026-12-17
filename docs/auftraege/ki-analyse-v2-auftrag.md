# Auftrag: KI-Prognose Version 2 – die KI analysiert selbst

Lies zuerst den KI-Plan in CLAUDE.md und den aktuellen Code von `/ai/forecast` (`services/ai_service.py`, `routers/ai.py`, Frontend Prognose-Seite).

## Ziel

Bisher entscheidet der Code schon viel selbst (z. B. was eine Fixzahlung ist) und die KI schätzt nur noch. Ab jetzt gilt:

- **Der Code liefert neutrale Fakten** (Häppchen): breit, exakt gerechnet, kurz und immer gleich aufgebaut – aber **ohne Urteile**.
- **Die KI analysiert selbst:** Sie sucht offen nach allen Mustern, Zusammenhängen, Auffälligkeiten und Risiken, die für eine realistische Prognose wichtig sind – auch nach solchen, an die wir nicht gedacht haben – und begründet alles.

## 1. Neue Häppchen (Backend)

Alles als kompakter Text, gleiche Reihenfolge, klare Überschriften. Nur Summen und Zahlen, keine Einzelbuchungen, keine Namen, keine E-Mails.

1. **Kopf:** heute, aktueller Kontostand, Zeitraum der Daten, Anzahl Monate mit Daten. Bei weniger als 6 Monaten ein Hinweis: "Wenig Daten – Muster vorsichtig beurteilen".
2. **Pro Monat** (alle verfügbaren Monate, höchstens 24): Einnahmen, Ausgaben, Saldo, Kontostand am Monatsende, tiefster Kontostand im Monat.
3. **Pro Monat und Kategorie:** Summe, Anzahl Buchungen, größte Einzelbuchung. Als kompakte Tabelle (eine Zeile pro Monat).
4. **Wann im Monat:** Ausgaben pro Monat in drei Abschnitten (Tag 1–10, 11–20, 21–Ende).
5. **Kandidaten für Wiederkehrendes** (ersetzt `find_recurring` als Urteil): gleiche Beschreibung, ähnlicher Betrag, in **mindestens 3** Monaten. Nur mit Belegen ausgeben: "in X von Y Monaten, Tag A–B, Betrag von … bis …". Ausdrücklich als "Kandidaten, bitte selbst beurteilen" überschreiben. Beschreibung auf höchstens 3 Wörter kürzen; sieht sie nach einem Personennamen aus, durch "Überweisung" ersetzen.
6. **Formel-Prognose** der App zum Vergleich (wie bisher).
7. **Frage:** Kontostand am Ende der nächsten 3 Monate.

Wenn der Text zu lang wird: ältere Monate (vor den letzten 12) nur noch als Monatszeile (Punkt 2) ohne Kategorien.

## 2. Neue Anweisung an Gemini

Sinngemäß:

> Du bist ein erfahrener Finanzanalyst in der App FinanceSEME. Ziel: eine möglichst realistische Prognose des Kontostands und ein ehrliches Bild der finanziellen Lage.
> Untersuche die Daten vollständig und offen. Suche alle Muster, Zusammenhänge zwischen Monaten und Kategorien, Auffälligkeiten und Risiken, die dafür wichtig sein könnten – auch solche, nach denen niemand gefragt hat. Beispiele wie Fixkosten, einmalige Ausgaben, Saison (z. B. Weihnachten, Urlaub) oder Veränderungen nach Ereignissen (z. B. Gehaltserhöhung) sind nur Beispiele, keine vollständige Liste.
> Prüfe für jede Beobachtung mehrere mögliche Erklärungen und wähle die wahrscheinlichste. Die Kandidaten für wiederkehrende Zahlungen sind nur Hinweise; entscheide selbst, ob etwas fix, einmalig oder saisonal ist.
> Belege jede Aussage mit den Daten und gib an, wie sicher du bist. Reichen die Daten nicht, sag das, statt zu raten. Erfinde keine Zahlen.
> Rechne drei Szenarien: vorsichtig, realistisch, optimistisch.

## 3. Neue Antwort (JSON, erzwungen und geprüft)

```json
{
  "months": [
    {"month": "YYYY-MM", "vorsichtig": 0.00, "realistisch": 0.00, "optimistisch": 0.00}
  ],
  "muster": [
    {"beschreibung": "...", "beleg": "...", "sicherheit": "hoch|mittel|niedrig"}
  ],
  "bericht": "...",
  "warnungen": ["..."]
}
```

Prüfen wie bisher: genau 3 Monate, gültige Zahlen als Decimal, vorsichtig ≤ realistisch ≤ optimistisch, höchstens 8 Muster, jedes mit Beleg und gültiger Sicherheit, Bericht vorhanden. Sonst 502 "KI-Antwort ungültig".

Modell und Tempo: vorerst wie bisher (`gemini-flash-lite-latest`). Probiere, ob eine etwas höhere Denkstufe noch unter 25 s bleibt, und nimm die höchste, die sicher passt. Miss und nenne die Zeiten.

## 4. Frontend, Prognose-Seite

- Gelbe Linie "KI-Schätzung" = realistischer Fall.
- Dazu ein helles, halbtransparentes Band zwischen vorsichtig und optimistisch.
- Unter dem Diagramm: Bericht, Warnungen und eine Liste "Erkannte Muster" (Beschreibung, Beleg, Sicherheit als kleines Etikett).
- Sonst alles wie bisher: automatisch ohne Button, "KI rechnet …", 24 h im Browser gemerkt, "KI neu berechnen", bei Fehler bleibt die Formel.

## 5. Tests

- Häppchen-Aufbau: Monatszeilen, Kategorien mit Anzahl und größter Buchung, Monatsabschnitte, Kandidaten erst ab 3 Monaten, Namen werden nicht mitgeschickt, Kürzen bei vielen Monaten.
- JSON-Prüfung: Szenarien in falscher Reihenfolge, fehlende Belege, ungültige Sicherheit, zu viele Muster werden abgelehnt.
- Bestehende Tests anpassen, alle grün.
- Einmal mit echtem Schlüssel und den Demo-Daten testen (inklusive Weihnachtsgeschenke und einer Gehaltserhöhung, falls im Demo-Skript nicht vorhanden: ergänzen). Mir die gesendeten Häppchen, die Antwort und die Zeit zeigen.

## 6. Abschluss

CHANGELOG eintragen, KI-Plan in CLAUDE.md aktualisieren (Version 2 beschreiben), committen und pushen. Präsentationen nicht ändern.
