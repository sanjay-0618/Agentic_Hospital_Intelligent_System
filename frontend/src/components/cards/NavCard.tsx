import { motion } from 'framer-motion';
import { LucideIcon } from 'lucide-react';

export function NavCard({ title, description, metric, status, Icon, href }: {
  title: string;
  description: string;
  metric: string;
  status: 'active' | 'idle' | 'alert';
  Icon: LucideIcon;
  href: string;
}) {
  const statusStyles = {
    active: 'bg-cyan-500/15 text-cyan-200',
    idle: 'bg-slate-700/70 text-slate-200',
    alert: 'bg-rose-500/10 text-rose-300',
  };

  return (
    <motion.a
      href={href}
      whileHover={{ y: -4 }}
      className={`group relative overflow-hidden rounded-3xl border border-slate-800/90 bg-slate-950/85 p-6 shadow-glow transition-all duration-300 hover:border-cyan-400/30 hover:bg-slate-900/95 ${statusStyles[status]}`}
    >
      <div className="flex items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <span className="inline-flex h-11 w-11 items-center justify-center rounded-2xl bg-slate-900/80 text-cyan-300 shadow-glow">
            <Icon className="h-5 w-5" />
          </span>
          <div>
            <h3 className="text-lg font-semibold text-white">{title}</h3>
            <p className="mt-1 text-sm text-slate-400">{description}</p>
          </div>
        </div>
        <span className="rounded-full bg-slate-900/75 px-3 py-1 text-xs uppercase tracking-[0.24em] text-slate-300">{metric}</span>
      </div>
      <div className="mt-5 h-1 rounded-full bg-slate-800/80"></div>
    </motion.a>
  );
}
