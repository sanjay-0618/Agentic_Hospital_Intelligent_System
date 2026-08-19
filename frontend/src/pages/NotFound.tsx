import { Link } from 'react-router-dom';
import { AlertTriangle } from 'lucide-react';

export function NotFound() {
  return (
    <div className="mx-auto flex min-h-screen max-w-3xl flex-col items-center justify-center px-6 text-center text-slate-200">
      <div className="rounded-[32px] border border-rose-500/20 bg-slate-950/90 p-12 shadow-glow">
        <AlertTriangle className="mx-auto h-16 w-16 text-rose-400" />
        <h1 className="mt-6 text-4xl font-semibold text-white">Page not found</h1>
        <p className="mt-4 text-slate-400">We could not locate that command center page. Return to the UAHIS dashboard to continue monitoring the hospital operations.</p>
        <Link to="/" className="mt-8 inline-flex rounded-3xl bg-cyan-500 px-6 py-3 text-sm font-semibold text-slate-950 transition hover:bg-cyan-400">
          Back to dashboard
        </Link>
      </div>
    </div>
  );
}
