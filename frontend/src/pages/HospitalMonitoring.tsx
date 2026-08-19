import { Bell, Globe2, HeartPulse, ShieldAlert } from 'lucide-react';
import { PageShell } from '../components/layout/PageShell';
import { StatusChip } from '../components/cards/StatusChip';

const alerts = [
  { label: 'ICU occupancy high', value: '87%', severity: 'warning' },
  { label: 'ER queue delay', value: '12 min', severity: 'warning' },
  { label: 'Staff coverage stable', value: '95%', severity: 'success' },
];

export function HospitalMonitoring() {
  return (
    <PageShell title="Hospital Monitoring" description="Mission control for live hospital performance and alerts">
      <div className="grid gap-6 xl:grid-cols-[1.1fr_0.9fr]">
        <section className="space-y-6 rounded-[32px] border border-slate-800/80 bg-slate-950/85 p-6 shadow-glow">
          <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <p className="text-sm uppercase tracking-[0.35em] text-cyan-300/80">Mission control</p>
              <h2 className="mt-2 text-3xl font-semibold text-white">Live hospital status board</h2>
            </div>
            <StatusChip label="All systems" tone="success" />
          </div>

          <div className="grid gap-4 lg:grid-cols-2">
            <div className="rounded-[28px] border border-slate-800/80 bg-slate-900/80 p-6">
              <div className="flex items-center gap-3 text-cyan-300">
                <HeartPulse className="h-5 w-5" />
                <p className="text-sm uppercase tracking-[0.35em]">Live metrics</p>
              </div>
              <div className="mt-6 grid gap-4">
                {['Total patients 1,842', 'Emergency load 23', 'Beds occupied 76%'].map((line) => (
                  <div key={line} className="rounded-3xl bg-slate-950/80 p-4 text-slate-200">{line}</div>
                ))}
              </div>
            </div>
            <div className="rounded-[28px] border border-slate-800/80 bg-slate-900/80 p-6">
              <div className="flex items-center gap-3 text-cyan-300">
                <Globe2 className="h-5 w-5" />
                <p className="text-sm uppercase tracking-[0.35em]">Department health</p>
              </div>
              <div className="mt-6 grid gap-4">
                {['Cardiology stable', 'Neurology moderate', 'Emergency high'].map((line) => (
                  <div key={line} className="rounded-3xl bg-slate-950/80 p-4 text-slate-200">{line}</div>
                ))}
              </div>
            </div>
          </div>

          <div className="rounded-[28px] border border-slate-800/80 bg-slate-900/80 p-6">
            <div className="flex items-center gap-3 text-white">
              <Bell className="h-5 w-5 text-cyan-300" />
              <p className="text-sm uppercase tracking-[0.35em]">Live event feed</p>
            </div>
            <div className="mt-6 space-y-3 rounded-3xl bg-slate-950/80 p-4 text-slate-300">
              <p>[08:12] Emergency admission triggered transfer to ICU.</p>
              <p>[08:08] Staff surge alert cleared for triage zone.</p>
            </div>
          </div>
        </section>

        <aside className="space-y-6">
          <div className="rounded-[32px] border border-slate-800/80 bg-slate-900/80 p-6 shadow-glow">
            <div className="flex items-center gap-3 text-cyan-300">
              <ShieldAlert className="h-5 w-5" />
              <p className="text-sm uppercase tracking-[0.35em]">Critical notifications</p>
            </div>
            <div className="mt-6 grid gap-4">
              {alerts.map((alert) => (
                <div key={alert.label} className="rounded-3xl bg-slate-950/80 p-4">
                  <div className="flex items-center justify-between gap-4">
                    <p className="text-white">{alert.label}</p>
                    <StatusChip tone={alert.severity === 'success' ? 'success' : 'warning'} label={alert.value} />
                  </div>
                </div>
              ))}
            </div>
          </div>
        </aside>
      </div>
    </PageShell>
  );
}
