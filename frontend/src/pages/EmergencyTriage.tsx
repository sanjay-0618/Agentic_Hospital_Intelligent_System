import { Activity, AlertTriangle, HeartPulse, ShieldAlert } from 'lucide-react';
import { PageShell } from '../components/layout/PageShell';
import { ResponsiveContainer, AreaChart, Area as RechartsArea, CartesianGrid, XAxis, YAxis, Tooltip } from 'recharts';
import { StatusChip } from '../components/cards/StatusChip';

const riskData = [
  { name: '00:00', risk: 62 },
  { name: '02:00', risk: 68 },
  { name: '04:00', risk: 73 },
  { name: '06:00', risk: 81 },
  { name: '08:00', risk: 88 },
  { name: '10:00', risk: 92 },
  { name: '12:00', risk: 97 },
];

export function EmergencyTriage() {
  return (
    <PageShell title="Emergency Triage" description="RL-powered emergency management with live severity and queue insights">
      <div className="grid gap-6 xl:grid-cols-[1.05fr_0.95fr]">
        <section className="space-y-6 rounded-[32px] border border-slate-800/80 bg-slate-950/85 p-6 shadow-glow">
          <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <p className="text-sm uppercase tracking-[0.35em] text-cyan-300/80">Critical command</p>
              <h2 className="mt-2 text-3xl font-semibold text-white">Live patient triage dashboard</h2>
            </div>
            <StatusChip label="RL active" tone="success" />
          </div>

          <div className="grid gap-4 xl:grid-cols-2">
            <div className="rounded-[28px] border border-slate-800/80 bg-slate-900/80 p-6">
              <div className="flex items-center gap-3 text-cyan-300">
                <Activity className="h-5 w-5" />
                <p className="text-sm uppercase tracking-[0.35em]">ESI prediction</p>
              </div>
              <div className="mt-6 grid gap-4 sm:grid-cols-2">
                <div className="rounded-3xl bg-slate-950/80 p-4">
                  <p className="text-sm text-slate-400">High-risk cases</p>
                  <p className="mt-2 text-3xl font-semibold text-white">18</p>
                </div>
                <div className="rounded-3xl bg-slate-950/80 p-4">
                  <p className="text-sm text-slate-400">ICU recommendation</p>
                  <p className="mt-2 text-3xl font-semibold text-white">7 candidates</p>
                </div>
              </div>
            </div>
            <div className="rounded-[28px] border border-slate-800/80 bg-slate-900/80 p-6">
              <div className="flex items-center gap-3 text-rose-300">
                <AlertTriangle className="h-5 w-5" />
                <p className="text-sm uppercase tracking-[0.35em]">Immediate alerts</p>
              </div>
              <div className="mt-6 space-y-3">
                <div className="rounded-3xl bg-slate-950/80 p-4">
                  <p className="text-sm text-slate-400">Alert</p>
                  <p className="mt-2 text-white">Patient X01 requires rapid transfer to cardiology.</p>
                </div>
                <div className="rounded-3xl bg-slate-950/80 p-4">
                  <p className="text-sm text-slate-400">Alert</p>
                  <p className="mt-2 text-white">Triage queue is approaching capacity threshold.</p>
                </div>
              </div>
            </div>
          </div>

          <div className="rounded-[28px] border border-slate-800/80 bg-slate-900/80 p-6">
            <div className="flex items-center justify-between gap-3">
              <div>
                <p className="text-sm uppercase tracking-[0.35em] text-cyan-300/80">Deterioration score</p>
                <h3 className="mt-2 text-xl font-semibold text-white">Realtime severity index</h3>
              </div>
              <StatusChip label="92%" tone="danger" />
            </div>
            <div className="mt-6 h-72">
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={riskData} margin={{ top: 10, right: 0, left: -10, bottom: 0 }}>
                  <defs>
                    <linearGradient id="riskGradient" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="0%" stopColor="#38bdf8" stopOpacity={0.9} />
                      <stop offset="100%" stopColor="#38bdf8" stopOpacity={0.12} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid stroke="#1a2938" vertical={false} />
                  <XAxis dataKey="name" tick={{ fill: '#94a3b8' }} axisLine={false} tickLine={false} />
                  <YAxis tick={{ fill: '#94a3b8' }} axisLine={false} tickLine={false} />
                  <Tooltip contentStyle={{ background: '#020617', border: '1px solid #334155' }} />
                  <RechartsArea type="monotone" dataKey="risk" stroke="#38bdf8" fill="url(#riskGradient)" strokeWidth={3} />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          </div>
        </section>

        <aside className="space-y-6">
          <div className="rounded-[32px] border border-slate-800/80 bg-slate-950/85 p-6 shadow-glow">
            <div className="flex items-center gap-3 text-white">
              <HeartPulse className="h-5 w-5 text-cyan-300" />
              <p className="text-sm uppercase tracking-[0.35em]">Live vitals</p>
            </div>
            <div className="mt-6 space-y-4">
              {['HR 118 bpm', 'SpO₂ 94%', 'BP 148/96 mmHg', 'RR 24 bpm'].map((item) => (
                <div key={item} className="rounded-3xl bg-slate-900/80 px-4 py-4 text-slate-200">
                  {item}
                </div>
              ))}
            </div>
          </div>
          <div className="rounded-[32px] border border-slate-800/80 bg-slate-900/80 p-6 shadow-glow">
            <div className="flex items-center gap-3 text-cyan-300">
              <ShieldAlert className="h-5 w-5" />
              <p className="text-sm uppercase tracking-[0.35em]">Priority routing</p>
            </div>
            <div className="mt-6 space-y-3">
              <p className="text-sm text-slate-400">ICU admission recommended for 3 patients within the next 30 mins.</p>
              <p className="text-sm text-slate-400">Bed allocation decisions are being optimized using live RL policies.</p>
            </div>
          </div>
        </aside>
      </div>
    </PageShell>
  );
}
