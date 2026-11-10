import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { useTheme } from "../hooks/useTheme";
import type { QueryResult } from "../lib/api";

const COLORS = ["#2563eb", "#16a34a", "#d97706"];

export default function ChartView({ result }: { result: QueryResult }) {
  const dark = useTheme((s) => s.resolved === "dark");
  const spec = result.chart;
  if (!spec) return null;

  const xi = result.columns.indexOf(spec.x);
  if (xi === -1) return null;
  const yIdx = spec.y.map((y) => result.columns.indexOf(y));
  if (yIdx.some((i) => i === -1)) return null;

  const data = result.rows.map((row) => {
    const o: Record<string, unknown> = { [spec.x]: row[xi] };
    spec.y.forEach((y, k) => {
      const v = row[yIdx[k]];
      o[y] = v === null || v === undefined ? null : Number(v);
    });
    if (spec.type === "scatter") o[spec.x] = Number(row[xi]);
    return o;
  });

  const common = { data, margin: { top: 8, right: 16, bottom: 8, left: 0 } };
  const axes = (
    <>
      <CartesianGrid strokeDasharray="3 3" opacity={dark ? 0.2 : 0.3} />
      <XAxis dataKey={spec.x} tick={{ fontSize: 11, fill: "currentColor" }} type={spec.type === "scatter" ? "number" : "category"} />
      <YAxis tick={{ fontSize: 11, fill: "currentColor" }} />
      <Tooltip contentStyle={{ backgroundColor: dark ? "#0f172a" : "#fff", border: `1px solid ${dark ? "#334155" : "#e2e8f0"}`, borderRadius: 6, fontSize: 12 }} labelStyle={{ color: dark ? "#e2e8f0" : "#0f172a" }} />
      {spec.y.length > 1 && <Legend />}
    </>
  );

  return (
    <div className="h-64 w-full text-slate-600 dark:text-slate-300" role="img" aria-label={`${spec.type} chart of ${spec.y.join(", ")} by ${spec.x}`}>
      <ResponsiveContainer>
        {spec.type === "bar" ? (
          <BarChart {...common}>
            {axes}
            {spec.y.map((y, k) => (
              <Bar key={y} dataKey={y} fill={COLORS[k % COLORS.length]} />
            ))}
          </BarChart>
        ) : spec.type === "line" ? (
          <LineChart {...common}>
            {axes}
            {spec.y.map((y, k) => (
              <Line key={y} dataKey={y} stroke={COLORS[k % COLORS.length]} dot={false} />
            ))}
          </LineChart>
        ) : (
          <ScatterChart margin={common.margin}>
            {axes}
            <Scatter data={data} dataKey={spec.y[0]} fill={COLORS[0]} />
          </ScatterChart>
        )}
      </ResponsiveContainer>
    </div>
  );
}
