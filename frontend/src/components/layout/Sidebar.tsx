import { NavLink } from 'react-router-dom';
import { motion } from 'framer-motion';
import { Activity, CalendarDays, Cog, Cpu, FileText, Globe2, ShieldCheck, Clock4, TrendingUp, UserSquare } from 'lucide-react';

const navItems = [
  { title: 'Dashboard', to: '/', icon: CalendarDays },
  { title: 'Appointment', to: '/appointment', icon: CalendarDays },
  { title: 'Patients', to: '/patients', icon: UserSquare },
  { title: 'Clinical', to: '/clinical', icon: FileText },
  { title: 'Triage', to: '/triage', icon: Activity },
  { title: 'Workflow', to: '/workflow', icon: Cog },
  { title: 'Operations', to: '/operations', icon: TrendingUp },
  { title: 'Agents', to: '/agents', icon: Cpu },
  { title: 'Monitoring', to: '/monitoring', icon: Clock4 },
  { title: 'Federated', to: '/federated', icon: Globe2 },
  { title: 'Compliance', to: '/compliance', icon: ShieldCheck },
];

export function Sidebar() {
  return (
    <aside className="w-80 shrink-0 border-r border-slate-800/80 bg-slate-950/80 backdrop-blur-xl px-4 py-6 text-slate-200 hidden xl:flex xl:flex-col">
      <div className="mb-10 flex items-center gap-4 border-b border-slate-800/80 pb-6">
        <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-cyan-500/15 text-cyan-300 shadow-glow">
          <CalendarDays className="h-6 w-6" />
        </div>
        <div>
          <p className="text-sm uppercase tracking-[0.35em] text-cyan-300/80">UAHIS Command Center</p>
          <h1 className="text-xl font-semibold text-slate-50">Hospital OS</h1>
        </div>
      </div>

      <nav className="space-y-2">
        {navItems.map((item) => {
          const Icon = item.icon;
          return (
            <NavLink
              key={item.to}
              to={item.to}
              className={({ isActive }) =>
                `group flex items-center gap-3 rounded-3xl px-4 py-3 text-sm font-medium transition-all duration-200 ${
                  isActive
                    ? 'bg-cyan-500/15 text-cyan-200 shadow-[0_0_0_1px_rgba(56,189,248,0.18)]'
                    : 'text-slate-400 hover:bg-slate-800/70 hover:text-slate-100'
                }`
              }
            >
              <motion.span whileHover={{ x: 4 }} className="inline-flex h-10 w-10 items-center justify-center rounded-2xl bg-slate-900/90 text-cyan-300 shadow-glow">
                <Icon className="h-5 w-5" />
              </motion.span>
              {item.title}
            </NavLink>
          );
        })}
      </nav>

      <div className="mt-auto rounded-3xl border border-slate-800/80 bg-slate-900/70 p-4 shadow-glow">
        <p className="text-xs uppercase tracking-[0.25em] text-slate-500">Live Sync</p>
        <div className="mt-3 flex items-center justify-between gap-4">
          <span className="text-sm font-semibold text-slate-50">Hospital telemetry</span>
          <span className="rounded-full bg-cyan-500/10 px-3 py-1 text-xs text-cyan-200">Connected</span>
        </div>
      </div>
    </aside>
  );
}
