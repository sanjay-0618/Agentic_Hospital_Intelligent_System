import { motion } from 'framer-motion';
import { Activity, CalendarDays, Cog, Cpu, FileText, Globe2, ShieldCheck, Clock4, TrendingUp, UserSquare } from 'lucide-react';
import { useMemo } from 'react';
import { NavCard } from '../components/cards/NavCard';
import { PageShell } from '../components/layout/PageShell';
import { useHospitalStore } from '../lib/store';

const iconMap = {
  CalendarDays,
  UserSquare,
  FileText,
  Activity,
  Cog,
  TrendingUp,
  Globe2,
  ShieldCheck,
  Clock4,
  Cpu,
};

export function Dashboard() {
  const { modules, metrics } = useHospitalStore();

  const highlights = useMemo(
    () => [
      { label: 'Live alerts', value: '4 critical', tone: 'danger' },
      { label: 'Workflow uptime', value: '99.7%', tone: 'success' },
      { label: 'AI adoption', value: '93%', tone: 'success' },
      { label: 'Queue stability', value: '6 min avg', tone: 'neutral' },
    ],
    [],
  );

  return (
    <PageShell title="Dashboard" description="UAHIS command hub — real-time hospital orchestration">
      <div className="grid gap-6 xl:grid-cols-[1.4fr_0.6fr]">
        <section className="space-y-6">
          <div className="rounded-[32px] border border-slate-800/80 bg-slate-950/85 p-6 shadow-glow">
            <div className="flex flex-col gap-6 lg:flex-row lg:items-center lg:justify-between">
              <div>
                <p className="text-sm uppercase tracking-[0.35em] text-cyan-300/80">Live hospital overview</p>
                <h2 className="mt-3 text-3xl font-semibold text-white">Unified AI operations in motion</h2>
                <p className="mt-3 max-w-2xl text-slate-400">Monitor patient flow, clinical workflows, emergency triage and federated intelligence from one secure command center.</p>
              </div>
              <div className="rounded-3xl bg-slate-900/80 p-5 text-center shadow-[inset_0_0_0_1px_rgba(56,189,248,0.08)]">
                <p className="text-sm uppercase tracking-[0.35em] text-cyan-300/80">AI Orchestration</p>
                <p className="mt-3 text-4xl font-semibold text-white">Real-time</p>
                <p className="mt-2 text-sm text-slate-400">Synchronized across 7 hospital layers.</p>
              </div>
            </div>
          </div>

          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            {metrics.map((metric) => (
              <div key={metric.title} className="rounded-3xl border border-slate-800/80 bg-slate-950/85 p-5 shadow-glow">
                <p className="text-sm uppercase tracking-[0.3em] text-slate-500">{metric.title}</p>
                <p className="mt-4 text-3xl font-semibold text-white">{metric.value}</p>
                <p className="mt-2 text-sm text-slate-400">{metric.delta} {metric.trend === 'up' ? '↗' : metric.trend === 'down' ? '↘' : '→'}</p>
              </div>
            ))}
          </div>

          <div className="grid gap-4 md:grid-cols-2">
            {highlights.map((item) => (
              <div key={item.label} className="rounded-3xl border border-slate-800/80 bg-slate-950/85 p-5 shadow-glow">
                <p className="text-sm text-slate-400">{item.label}</p>
                <p className={`mt-3 text-2xl font-semibold ${item.tone === 'danger' ? 'text-rose-300' : item.tone === 'success' ? 'text-cyan-300' : 'text-slate-100'}`}>{item.value}</p>
              </div>
            ))}
          </div>
        </section>

        <section className="space-y-6">
          <div className="rounded-[32px] border border-slate-800/80 bg-slate-950/85 p-6 shadow-glow">
            <div className="flex items-center justify-between gap-6">
              <div>
                <p className="text-sm uppercase tracking-[0.35em] text-cyan-300/80">Active orchestration status</p>
                <p className="mt-2 text-xl font-semibold text-white">AI module network is stable</p>
              </div>
              <div className="rounded-3xl bg-slate-900/80 px-4 py-3 text-sm text-cyan-200">Last refresh 08s ago</div>
            </div>
            <div className="mt-6 grid gap-4">
              {metrics.map((metric, idx) => (
                <div key={metric.title} className="grid grid-cols-[1fr_90px] items-center gap-4 rounded-3xl bg-slate-900/80 px-5 py-4">
                  <div>
                    <p className="text-sm text-slate-300">{metric.title}</p>
                    <p className="mt-2 text-lg font-semibold text-white">{metric.value}</p>
                  </div>
                  <span className="text-right text-sm text-slate-400">Trend {metric.trend === 'up' ? '↗' : metric.trend === 'down' ? '↘' : '→'}</span>
                </div>
              ))}
            </div>
          </div>

          <div className="grid gap-4">
            {modules.slice(0, 4).map((card) => {
              const Icon = iconMap[card.icon as keyof typeof iconMap] ?? CalendarDays;
              return <NavCard key={card.id} title={card.title} description={card.description} metric={card.metric} status={card.status} Icon={Icon} href={card.route} />;
            })}
          </div>
        </section>
      </div>

      <section className="mt-8 rounded-[32px] border border-slate-800/80 bg-slate-950/85 p-6 shadow-glow">
        <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <p className="text-sm uppercase tracking-[0.35em] text-cyan-300/80">Operational scope</p>
            <h2 className="mt-2 text-2xl font-semibold text-white">Live module navigation</h2>
          </div>
          <p className="text-sm text-slate-400">Tap into any layer and continue the hospital orchestration workflow.</p>
        </div>

        <div className="mt-6 grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {modules.map((card) => {
            const Icon = iconMap[card.icon as keyof typeof iconMap] ?? CalendarDays;
            return <NavCard key={card.id} title={card.title} description={card.description} metric={card.metric} status={card.status} Icon={Icon} href={card.route} />;
          })}
        </div>
      </section>
    </PageShell>
  );
}
