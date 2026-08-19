import { Bell, Search, Sparkles } from 'lucide-react';

export function Topbar() {
  return (
    <header className="sticky top-0 z-30 border-b border-slate-800/80 bg-slate-950/80 backdrop-blur-xl px-6 py-4">
      <div className="flex flex-col gap-4 xl:flex-row xl:items-center xl:justify-between">
        <div>
          <p className="text-xs uppercase tracking-[0.32em] text-cyan-300/80">Enterprise AI Hospital OS</p>
          <h2 className="mt-2 text-2xl font-semibold text-white">Mission control — live operations</h2>
        </div>

        <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
          <div className="relative flex items-center overflow-hidden rounded-3xl border border-slate-800/80 bg-slate-900/80 px-4 py-3 text-slate-300 shadow-glow">
            <Search className="mr-2 h-4 w-4 text-cyan-300" />
            <input
              className="w-full bg-transparent text-sm text-slate-200 placeholder:text-slate-500 focus:outline-none"
              placeholder="Search patients, agents, workflows..."
            />
          </div>
          <button className="inline-flex items-center gap-2 rounded-3xl bg-cyan-500/15 px-5 py-3 text-sm font-medium text-cyan-200 transition hover:bg-cyan-500/25">
            <Sparkles className="h-4 w-4" />
            Quick action
          </button>
          <button className="inline-flex h-12 w-12 items-center justify-center rounded-3xl border border-slate-800/80 bg-slate-900/80 text-slate-300 transition hover:bg-slate-800">
            <Bell className="h-5 w-5" />
          </button>
        </div>
      </div>
    </header>
  );
}
