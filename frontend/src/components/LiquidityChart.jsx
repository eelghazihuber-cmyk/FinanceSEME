import { Area, CartesianGrid, ComposedChart, Legend, Line, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { euro, monthName, shortDate } from "../lib/format.js";

// Liquiditätsverlauf: durchgezogen = echter Stand, gestrichelt = Prognose, gelb = KI-Schätzung,
// helles gelbes Band = KI-Spanne von vorsichtig bis optimistisch.
// Props: points = [{ day, balance, is_forecast }], buffer = Mindestpuffer (optional),
//        aiPoints = [{ day, balance, low, high }] (optional, KI-Schätzung an den Monatsenden),
//        historyMonths = so viele Monate Verlauf vor heute zeigen (optional, ohne Angabe: alles)

// "2026-12-17" <-> Zeitstempel (UTC, damit keine Zeitzone dazwischenfunkt)
const toTime = (iso) => Date.UTC(Number(iso.slice(0, 4)), Number(iso.slice(5, 7)) - 1, Number(iso.slice(8, 10)));
const toIso = (t) => new Date(t).toISOString().slice(0, 10);

// Gleicher Tag n Monate früher (bei kurzen Monaten der letzte Tag), als "YYYY-MM-DD"
function monthsBefore(iso, n) {
  const d = new Date(toTime(iso));
  const target = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() - n, 1));
  const lastDay = new Date(Date.UTC(target.getUTCFullYear(), target.getUTCMonth() + 1, 0)).getUTCDate();
  target.setUTCDate(Math.min(d.getUTCDate(), lastDay));
  return toIso(target.getTime());
}

// Monatsanfänge im sichtbaren Bereich als Achsenbeschriftung
function monthTicks(from, to) {
  const ticks = [];
  const d = new Date(from);
  let t = Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + (d.getUTCDate() === 1 ? 0 : 1), 1);
  while (t <= to) {
    ticks.push(t);
    const m = new Date(t);
    t = Date.UTC(m.getUTCFullYear(), m.getUTCMonth() + 1, 1);
  }
  return ticks;
}

// y-Achse nur über das, was man sieht (Verlauf, Prognose, KI-Band, Puffer), mit etwas Rand und runden Strichen
// (Schritte 1, 2, 2,5 oder 5 mal 10^n, höchstens ca. 6 Striche). Liefert { domain, ticks }.
function yAxis(rows, buffer) {
  const values = rows.flatMap((r) => [r.ist, r.prognose, r.ki, ...(r.kiBand ?? [])]).filter((v) => v !== null);
  if (buffer > 0) values.push(buffer);
  if (!values.length) return { domain: ["auto", "auto"], ticks: undefined };
  const min = Math.min(...values);
  const max = Math.max(...values);
  const pad = Math.max((max - min) * 0.05, 50);
  const range = max - min + 2 * pad;
  const power = 10 ** Math.floor(Math.log10(range));
  const step = [0.1, 0.2, 0.25, 0.5, 1, 2, 2.5, 5].map((f) => f * power).find((st) => range / st <= 6);
  const low = Math.floor((min - pad) / step) * step;
  const high = Math.ceil((max + pad) / step) * step;
  const ticks = [];
  for (let v = low; v <= high + step / 2; v += step) ticks.push(Math.round(v));
  return { domain: [low, high], ticks };
}

export default function LiquidityChart({ points, buffer, aiPoints = [], historyMonths = null }) {
  const lastReal = points.filter((p) => !p.is_forecast).at(-1);
  const rows = new Map();
  const row = (day) => {
    if (!rows.has(day)) rows.set(day, { day, t: toTime(day), ist: null, prognose: null, ki: null, kiBand: null });
    return rows.get(day);
  };
  for (const p of points) {
    row(p.day).ist = p.is_forecast ? null : Number(p.balance);
    // Die Prognose startet beim letzten echten Punkt, damit die Linien verbunden sind
    if (p.is_forecast || p === lastReal) row(p.day).prognose = Number(p.balance);
  }
  if (aiPoints.length && lastReal) {
    // Auch die KI-Linie startet beim heutigen Kontostand
    row(lastReal.day).ki = Number(lastReal.balance);
    row(lastReal.day).kiBand = [Number(lastReal.balance), Number(lastReal.balance)];
    for (const p of aiPoints) {
      row(p.day).ki = Number(p.balance);
      if (p.low !== undefined && p.high !== undefined) row(p.day).kiBand = [Number(p.low), Number(p.high)];
    }
  }
  let data = [...rows.values()].sort((a, b) => a.t - b.t);

  // Nur die letzten historyMonths Monate Verlauf; am linken Rand beginnt die Linie mit dem damaligen Kontostand
  if (historyMonths && lastReal) {
    const from = monthsBefore(lastReal.day, historyMonths);
    const before = data.filter((r) => r.day < from && r.ist !== null).at(-1);
    data = data.filter((r) => r.day >= from);
    if (before && data[0]?.day !== from) data.unshift({ ...before, day: from, t: toTime(from), prognose: null });
  }

  if (!points.length) return <p className="muted">Noch keine Daten.</p>;

  const start = data[0].t;
  const end = data.at(-1).t;
  const y = yAxis(data, buffer);

  return (
    <ResponsiveContainer width="100%" height={300}>
      <ComposedChart data={data} margin={{ top: 8, right: 16, bottom: 0, left: 8 }}>
        <CartesianGrid stroke="#e7e7e2" vertical={false} />
        {/* Zeitachse: gleich lange Zeiträume sind gleich breit, egal wie viele Buchungen es gibt */}
        <XAxis
          dataKey="t"
          type="number"
          scale="time"
          domain={[start, end]}
          ticks={monthTicks(start, end)}
          tickFormatter={(t) => monthName(toIso(t))}
          minTickGap={16}
        />
        <YAxis domain={y.domain} ticks={y.ticks} tickFormatter={(v) => euro(v).replace(",00", "")} width={90} />
        <Tooltip
          formatter={(v) => (Array.isArray(v) ? `${euro(v[0])} bis ${euro(v[1])}` : euro(v))}
          labelFormatter={(t) => shortDate(toIso(t))}
        />
        <Legend />
        {buffer > 0 && <ReferenceLine y={buffer} stroke="#c9492e" strokeDasharray="4 4" label="Puffer" />}
        {/* Ohne Einblend-Animation: sonst wächst die Linie bei jedem Umschalten neu über die Zeitachse */}
        <Line isAnimationActive={false} type="stepAfter" dataKey="ist" name="Kontostand" stroke="#1d7350" strokeWidth={2} dot={false} />
        <Line isAnimationActive={false} type="linear" dataKey="prognose" name="Prognose" stroke="#1d7350" strokeWidth={2} strokeDasharray="6 5" dot={false} connectNulls />
        {aiPoints.length > 0 && (
          <Area
            isAnimationActive={false}
            type="monotone"
            dataKey="kiBand"
            name="KI-Spanne (vorsichtig bis optimistisch)"
            stroke="none"
            fill="#e0a526"
            fillOpacity={0.18}
            connectNulls
            activeDot={false}
          />
        )}
        {aiPoints.length > 0 && (
          <Line isAnimationActive={false} type="monotone" dataKey="ki" name="KI-Schätzung (realistisch)" stroke="#c98a0c" strokeWidth={2.5} dot connectNulls />
        )}
      </ComposedChart>
    </ResponsiveContainer>
  );
}
