import { useState } from "react";
import {
  Bar,
  BarChart,
  Brush,
  CartesianGrid,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { useTheme } from "../hooks/useTheme";
import type { QueryResult } from "../lib/api";

const COLORS = ["#71834d", "#df7859", "#8a5d7e", "#e0ad35", "#a39857"];
type ViewKind = "bar" | "line" | "scatter";

function display(value: unknown): string {
  if (typeof value === "number") return new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 }).format(value);
  return String(value ?? "—");
}

export default function ChartView({ result }: { result: QueryResult }) {
  const dark = useTheme((s) => s.resolved === "dark");
  const spec = result.chart;
  const [view, setView] = useState<ViewKind>(spec?.type ?? "bar");
  const [hidden, setHidden] = useState<string[]>([]);
  const [selected, setSelected] = useState<string | number | null>(null);
  const [brush, setBrush] = useState<[number, number] | null>(null);
  if (!spec) return null;

  const xi = result.columns.indexOf(spec.x);
  if (xi === -1) return null;
  const yIdx = spec.y.map((y) => result.columns.indexOf(y));
  if (yIdx.some((i) => i === -1)) return null;

  const data = result.rows.map((row) => {
    const item: Record<string, unknown> = { [spec.x]: row[xi] };
    spec.y.forEach((y, k) => {
      const value = row[yIdx[k]];
      item[y] = value === null || value === undefined ? null : Number(value);
    });
    if (view === "scatter") item[spec.x] = Number(row[xi]);
    return item;
  });

  const shown = spec.y.filter((key) => !hidden.includes(key));
  const visibleData = brush ? data.slice(brush[0], brush[1] + 1) : data;
  const tick = dark ? "#aaa594" : "#777568";
  const grid = dark ? "#393a31" : "#e8e1d3";
  const tooltipBg = dark ? "#24251f" : "#fffdf8";
  const tooltipBorder = dark ? "#47483c" : "#e6dfcf";

  function selectPoint(payload: { activeLabel?: string | number } | undefined) {
    if (payload?.activeLabel !== undefined) {
      setSelected((old) => old === payload.activeLabel ? null : payload.activeLabel!);
    }
  }

  const controls = spec.type === "scatter" ? ["scatter"] as const : ["bar", "line"] as const;
  const common = { data: visibleData, margin: { top: 10, right: 18, bottom: 8, left: 2 } };
  const axis = (
    <>
      <CartesianGrid stroke={grid} strokeDasharray="3 5" vertical={false} />
      <XAxis
        dataKey={spec.x}
        type={view === "scatter" ? "number" : "category"}
        tick={{ fontSize: 11, fill: tick }}
        axisLine={{ stroke: grid }} tickLine={false}
        interval={data.length > 12 ? "preserveStartEnd" : 0}
      />
      <YAxis dataKey={view === "scatter" ? shown[0] : undefined}
        tick={{ fontSize: 11, fill: tick }} axisLine={false} tickLine={false} width={58} />
      <Tooltip
        cursor={{ fill: dark ? "#34372c" : "#f3f0e3", opacity: 0.8 }}
        contentStyle={{ background: tooltipBg, border: `1px solid ${tooltipBorder}`, borderRadius: 12,
          boxShadow: "0 12px 32px rgba(14, 35, 43, .14)", padding: "10px 13px", fontSize: 12 }}
        labelStyle={{ color: dark ? "#f0eadc" : "#34352a", fontWeight: 700, marginBottom: 5 }}
        formatter={(value, name) => [display(value), String(name)]}
      />
      {selected !== null && <ReferenceLine x={selected} stroke="#df7859" strokeDasharray="4 4" />}
    </>
  );

  return (
    <section className="chart-panel" aria-label={`${spec.type} chart of ${spec.y.join(", ")} by ${spec.x}`}>
      <header className="chart-head">
        <div>
          <p className="chart-eyebrow">VISUAL EXPLORER</p>
          <h3 className="chart-title">{spec.y.join(" + ")} <span>by</span> {spec.x}</h3>
        </div>
        <div className="chart-switch" role="group" aria-label="Chart style">
          {controls.map((kind) => (
            <button key={kind} type="button" aria-pressed={view === kind} onClick={() => { setView(kind); setSelected(null); }}>
              {kind === "bar" ? "Bars" : kind === "line" ? "Line" : "Scatter"}
            </button>
          ))}
        </div>
      </header>

      <div className="chart-legend" aria-label="Toggle chart series">
        {spec.y.map((key, i) => (
          <button key={key} type="button" aria-pressed={!hidden.includes(key)}
            className={hidden.includes(key) ? "is-muted" : ""}
            onClick={() => setHidden((old) => old.includes(key) ? old.filter((v) => v !== key) : [...old, key])}>
            <span style={{ backgroundColor: COLORS[i % COLORS.length] }} />{key}
          </button>
        ))}
      </div>

      <div className="chart-stage">
        {shown.length === 0 ? (
          <div className="chart-empty">Turn on a series above to see it here.</div>
        ) : (
          <ResponsiveContainer width="100%" height="100%">
            {view === "bar" ? (
              <BarChart {...common} onClick={selectPoint}>
                {axis}
                {shown.map((key) => {
                  const color = COLORS[spec.y.indexOf(key) % COLORS.length];
                  return <Bar key={key} dataKey={key} fill={color} radius={[5, 5, 0, 0]} maxBarSize={48}
                    activeBar={{ stroke: color, strokeWidth: 2, fillOpacity: 0.76 }} />;
                })}
              </BarChart>
            ) : view === "line" ? (
              <LineChart {...common} onClick={selectPoint}>
                {axis}
                {shown.map((key) => {
                  const color = COLORS[spec.y.indexOf(key) % COLORS.length];
                  return <Line key={key} dataKey={key} stroke={color} strokeWidth={2.5}
                    activeDot={{ r: 6, stroke: dark ? "#24251f" : "#fffdf8", strokeWidth: 3 }}
                    dot={{ r: data.length > 24 ? 0 : 3, fill: color, strokeWidth: 0 }} />;
                })}
              </LineChart>
            ) : (
              <ScatterChart margin={common.margin} onClick={selectPoint}>
                {axis}
                {shown.map((key) => <Scatter key={key} data={visibleData} dataKey={key}
                  fill={COLORS[spec.y.indexOf(key) % COLORS.length]} />)}
              </ScatterChart>
            )}
          </ResponsiveContainer>
        )}
      </div>

      {data.length > 12 && view !== "scatter" && (
        <div className="chart-brush" aria-label="Chart range selector">
          <ResponsiveContainer width="100%" height={48}>
            <BarChart data={data} margin={{ top: 0, right: 18, bottom: 0, left: 2 }}>
              <Bar dataKey={spec.y[0]} fill={COLORS[0]} fillOpacity={0.22} isAnimationActive={false} />
              <Brush dataKey={spec.x} height={28} travellerWidth={10} startIndex={brush?.[0] ?? 0}
                endIndex={brush?.[1] ?? data.length - 1} onChange={(range) => {
                  if (range.startIndex !== undefined && range.endIndex !== undefined) {
                    setBrush([range.startIndex, range.endIndex]);
                  }
                }} fill={dark ? "#34372c" : "#ece8d7"} stroke="#71834d" />
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}

      <footer className="chart-foot">
        <span>{selected === null ? "Click a mark to inspect a value" : <>Selected <b>{display(selected)}</b></>}</span>
        {selected !== null && <button type="button" onClick={() => setSelected(null)}>Clear focus</button>}
        <span>{visibleData.length} of {data.length} points</span>
      </footer>
    </section>
  );
}
