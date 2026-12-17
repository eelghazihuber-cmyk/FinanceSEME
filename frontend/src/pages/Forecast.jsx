import { useEffect, useState } from "react";
import { api } from "../api/client.js";
import { useSession } from "../auth.jsx";
import LiquidityChart from "../components/LiquidityChart.jsx";
import { cachedAiForecast, loadAiForecast, monthEnd } from "../lib/aiForecast.js";
import { euro } from "../lib/format.js";

export default function Forecast() {
  const session = useSession();
  const userId = session?.user?.id;
  // 3 Monate voraus: so lang wie die KI-Schätzung und der Standard-Verlauf, damit beide Seiten gleich breit sind
  const [months, setMonths] = useState(3);
  const [buffer, setBuffer] = useState(500);
  // Wie viel Verlauf vor heute das Diagramm zeigt: 3 Monate, damit Verlauf und Prognose etwa gleich viel Platz haben
  const [historyMonths, setHistoryMonths] = useState(3);
  const [points, setPoints] = useState([]);
  const [shortfalls, setShortfalls] = useState([]);
  const [error, setError] = useState(null);
  // KI-Schätzung: { loading } | { data, savedAt } | { error }
  const [ai, setAi] = useState(() => (userId && cachedAiForecast(userId)) || { loading: true });

  // Normale Prognose: sofort laden, unabhängig von der KI
  useEffect(() => {
    Promise.all([api.getForecast(months), api.getShortfalls(buffer, months)])
      .then(([p, s]) => {
        setPoints(p);
        setShortfalls(s);
        setError(null);
      })
      .catch((e) => setError(e.message));
  }, [months, buffer]);

  // KI-Schätzung: automatisch danach laden (aus dem Speicher, wenn jünger als 24 Stunden)
  const loadAi = (force = false) => {
    if (!userId) return;
    setAi((old) => ({ ...old, loading: true }));
    loadAiForecast(userId, { force })
      .then(setAi)
      .catch((e) => setAi({ error: e.message }));
  };
  useEffect(() => loadAi(), [userId]); // eslint-disable-line react-hooks/exhaustive-deps

  // Gelbe Linie = realistischer Fall, helles Band = vorsichtig bis optimistisch
  const aiPoints =
    ai.data?.months.map((m) => ({ day: monthEnd(m.month), balance: m.realistisch, low: m.vorsichtig, high: m.optimistisch })) ?? [];

  return (
    <>
      <h1>Prognose</h1>
      {error && <p className="error">{error}</p>}
      <section className="card">
        <div className="inline">
          <label>
            Monate voraus{" "}
            <select value={months} onChange={(e) => setMonths(Number(e.target.value))}>
              {[3, 6, 12].map((m) => (
                <option key={m} value={m}>
                  {m}
                </option>
              ))}
            </select>
          </label>
          <label>
            Verlauf zeigen{" "}
            <select value={historyMonths ?? "all"} onChange={(e) => setHistoryMonths(e.target.value === "all" ? null : Number(e.target.value))}>
              <option value={3}>3 Monate</option>
              <option value={6}>6 Monate</option>
              <option value="all">alles</option>
            </select>
          </label>
          <label>
            Mindestpuffer in €{" "}
            <input type="number" step="50" min="0" value={buffer} onChange={(e) => setBuffer(Number(e.target.value))} />
          </label>
        </div>
        <LiquidityChart points={points} buffer={buffer} aiPoints={aiPoints} historyMonths={historyMonths} />
        {shortfalls.length > 0 ? (
          <p className="error">
            Achtung: Am {new Date(shortfalls[0].day).toLocaleDateString("de-AT")} fällt der Kontostand voraussichtlich auf{" "}
            {euro(shortfalls[0].balance)}, also unter den Puffer von {euro(buffer)}.
          </p>
        ) : (
          <p className="muted">Kein Engpass unter {euro(buffer)} in den nächsten {months} Monaten erwartet.</p>
        )}
        <p className="muted small">
          Prognose: Durchschnitt der letzten 3 Monate fortgeschrieben. KI-Schätzung: Kontostand am Ende der nächsten 3 Monate,
          geschätzt von Google Gemini aus Monatssummen (Linie = realistisch, Band = vorsichtig bis optimistisch). Ohne Gewähr.
        </p>
      </section>

      <AiReport ai={ai} onReload={() => loadAi(true)} />
    </>
  );
}

function AiReport({ ai, onReload }) {
  const reload = (
    <button className="link" onClick={onReload} disabled={ai.loading}>
      KI neu berechnen
    </button>
  );

  return (
    <section className="card">
      <h2>KI-Schätzung</h2>
      {ai.loading && <p className="muted">KI rechnet …</p>}
      {!ai.loading && ai.error && (
        <p className="muted small">
          Die KI-Schätzung ist gerade nicht verfügbar ({ai.error}). Die normale Prognose oben gilt weiter. {reload}
        </p>
      )}
      {ai.data && (
        <>
          <p style={{ whiteSpace: "pre-wrap" }}>{ai.data.bericht}</p>
          {ai.data.warnungen.length > 0 && (
            <ul>
              {ai.data.warnungen.map((w) => (
                <li key={w} className="error">
                  {w}
                </li>
              ))}
            </ul>
          )}
          {ai.data.muster.length > 0 && (
            <>
              <h3>Erkannte Muster</h3>
              <ul className="patterns">
                {ai.data.muster.map((p) => (
                  <li key={p.beschreibung + p.beleg}>
                    <span className={`tag tag-${p.sicherheit}`} title="Wie sicher die KI ist">
                      {p.sicherheit}
                    </span>{" "}
                    <strong>{p.beschreibung}</strong>
                    <div className="muted small">Beleg: {p.beleg}</div>
                  </li>
                ))}
              </ul>
            </>
          )}
          <p className="muted small">
            {ai.data.months
              .map((m) => `${m.month}: ${euro(m.realistisch)} (${euro(m.vorsichtig)} bis ${euro(m.optimistisch)})`)
              .join(" · ")}
            <br />
            Stand {new Date(ai.savedAt).toLocaleString("de-AT", { dateStyle: "short", timeStyle: "short" })} · {reload}
          </p>
        </>
      )}
    </section>
  );
}
