import { api } from "../api/client.js";

// KI-Schätzung 24 Stunden im Browser merken (pro Nutzer), um das kostenlose Gemini-Limit zu schonen.
// "v2": Version 2 hat Szenarien und Muster; alte Einträge (nur "balance") werden nicht mehr gelesen.
const MAX_AGE_MS = 24 * 60 * 60 * 1000;
const key = (userId) => `financeseme:ki-prognose-v2:${userId}`;

// Läuft schon eine Anfrage, hängen sich weitere daran (React ruft Effekte im StrictMode doppelt auf)
const running = new Map();

export function cachedAiForecast(userId) {
  try {
    const saved = JSON.parse(localStorage.getItem(key(userId)));
    const valid = saved?.data?.months?.[0]?.realistisch !== undefined && Array.isArray(saved.data.muster);
    if (valid && Date.now() - saved.savedAt < MAX_AGE_MS) return saved;
  } catch {
    // kaputter Eintrag: einfach neu laden
  }
  return null;
}

// Liefert { data, savedAt }: aus dem Speicher, oder neu vom Backend, wenn zu alt oder force = true
export function loadAiForecast(userId, { force = false } = {}) {
  if (!force) {
    const saved = cachedAiForecast(userId);
    if (saved) return Promise.resolve(saved);
  }
  if (running.has(userId)) return running.get(userId);

  const request = api
    .getAiForecast()
    .then((data) => {
      const saved = { data, savedAt: Date.now() };
      localStorage.setItem(key(userId), JSON.stringify(saved));
      return saved;
    })
    .finally(() => running.delete(userId));
  running.set(userId, request);
  return request;
}

// "2027-01" -> "2027-01-31": die KI schätzt den Kontostand am Monatsende
export function monthEnd(month) {
  const [year, m] = month.split("-").map(Number);
  const lastDay = new Date(year, m, 0).getDate();
  return `${month}-${String(lastDay).padStart(2, "0")}`;
}
