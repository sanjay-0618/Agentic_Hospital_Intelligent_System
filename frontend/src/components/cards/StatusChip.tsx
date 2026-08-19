export function StatusChip({ label, tone }: { label: string; tone: 'success' | 'warning' | 'danger' | 'neutral' }) {
  const classes = {
    success: 'bg-cyan-500/15 text-cyan-200 border-cyan-500/20',
    warning: 'bg-amber-500/10 text-amber-200 border-amber-500/20',
    danger: 'bg-rose-500/10 text-rose-200 border-rose-500/20',
    neutral: 'bg-slate-800/70 text-slate-300 border-slate-700/80',
  };
  return <span className={`inline-flex rounded-full border px-3 py-1 text-xs font-medium ${classes[tone]}`}>{label}</span>;
}
