import { BarChart, Bar, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { Activity, ClipboardList, Users, MapPin } from 'lucide-react';
import { PageShell } from '../components/layout/PageShell';
import { StatusChip } from '../components/cards/StatusChip';

const occupancyData = [
  { name: 'ER', value: 82 },
  { name: 'ICU', value: 91 },
  { name: 'Ward', value: 68 },
  { name: 'Surgery', value: 74 },
];

export function OperationsOptimization() {
  return (
    <PageShell title="Operations Optimization" description="Hospital operations intelligence for capacity, staffing and discharge forecasting">
      <div className="grid gap-6 xl:grid-cols-[1.1fr_0.9fr]">
        <section className="space-y-6 rounded-[32px] border border-slate-800/80 bg-slate-950/85 p-6 shadow-glow">
          <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <p className="text-sm uppercase tracking-[0.35em] text-cyan-300/80">Operations intelligence</p>
              <h2 className="mt-2 text-3xl font-semibold text-white">Resource optimization and predictive flow</h2>
            </div>
            <StatusChip label="RL optimizing" tone="success" />
          </div>

          <div className="grid gap-4 xl:grid-cols-2">
            <div className="rounded-[28px] border border-slate-800/80 bg-slate-900/80 p-6">
              <div className="flex items-center gap-3 text-cyan-300">
                <MapPin className="h-5 w-5" />
                <p className="text-sm uppercase tracking-[0.35em]">Bed allocation</p>
              </div>
              <div className="mt-6 space-y-4">
                <div className="rounded-3xl bg-slate-950/80 p-4">
                  <p className="text-sm text-slate-400">Ward occupancy</p>
                  <p className="mt-2 text-3xl font-semibold text-white">76%</p>
                </div>
                <div className="rounded-3xl bg-slate-950/80 p-4">
                  <p className="text-sm text-slate-400">Available beds</p>
                  <p className="mt-2 text-3xl font-semibold text-white">42</p>
                </div>
              </div>
            </div>
            <div className="rounded-[28px] border border-slate-800/80 bg-slate-900/80 p-6">
              <div className="flex items-center gap-3 text-white">
                <ClipboardList className="h-5 w-5 text-cyan-300" />
                <p className="text-sm uppercase tracking-[0.35em]">Staff scheduling</p>
              </div>
              <div className="mt-6 space-y-4">
                <p className="text-slate-400">Nurse coverage is optimized for the current surge window.</p>
                <div className="rounded-3xl bg-slate-950/80 p-4">
                  <p className="text-sm text-slate-400">Shift imbalances</p>
                  <p className="mt-2 text-2xl font-semibold text-white">2 gaps</p>
                </div>
              </div>
            </div>
          </div>

          <div className="rounded-[28px] border border-slate-800/80 bg-slate-900/80 p-6">
            <div className="flex items-center gap-3 text-slate-200">
              <Activity className="h-5 w-5 text-cyan-300" />
              <p className="text-sm uppercase tracking-[0.35em]">Occupancy prediction</p>
            </div>
            <div className="mt-6 h-72">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={occupancyData} margin={{ top: 10, right: 0, left: 0, bottom: 5 }}>
                  <CartesianGrid vertical={false} stroke="#1f2937" />
                  <XAxis dataKey="name" tick={{ fill: '#94a3b8' }} axisLine={false} tickLine={false} />
                  <YAxis tick={{ fill: '#94a3b8' }} axisLine={false} tickLine={false} />
                  <Tooltip contentStyle={{ background: '#020617', border: '1px solid #334155' }} />
                  <Bar dataKey="value" fill="#38bdf8" radius={[12, 12, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>
        </section>

        <aside className="space-y-6">
          <div className="rounded-[32px] border border-slate-800/80 bg-slate-950/85 p-6 shadow-glow">
            <div className="flex items-center gap-3 text-cyan-300">
              <Users className="h-5 w-5" />
              <p className="text-sm uppercase tracking-[0.35em]">Queue optimization</p>
            </div>
            <div className="mt-6 space-y-4 rounded-[28px] bg-slate-900/80 p-4 text-slate-300">
              <p>Current patient throughput is on target.</p>
              <p>Discharge forecast predicts 18 beds freed in the next 4 hours.</p>
            </div>
          </div>
          <div className="rounded-[32px] border border-slate-800/80 bg-slate-900/80 p-6 shadow-glow">
            <div className="flex items-center gap-3 text-slate-200">
              <Activity className="h-5 w-5 text-cyan-300" />
              <p className="text-sm uppercase tracking-[0.35em]">Utilization insight</p>
            </div>
            <div className="mt-5 space-y-4">
              <div className="rounded-3xl bg-slate-950/80 p-4">
                <p className="text-sm text-slate-400">Current throughput</p>
                <p className="mt-2 text-2xl font-semibold text-white">144 patients</p>
              </div>
              <div className="rounded-3xl bg-slate-950/80 p-4">
                <p className="text-sm text-slate-400">Forecast reward</p>
                <p className="mt-2 text-2xl font-semibold text-white">+12.8%</p>
              </div>
            </div>
          </div>
        </aside>
      </div>
    </PageShell>
  );
}
