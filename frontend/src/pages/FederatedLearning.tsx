import { Globe2, Layers, ShieldCheck, Wifi } from 'lucide-react';
import { PageShell } from '../components/layout/PageShell';
import { StatusChip } from '../components/cards/StatusChip';

const nodes = [
  { label: 'UAHIS Mumbai', status: 'online' },
  { label: 'UAHIS Delhi', status: 'online' },
  { label: 'UAHIS Bangalore', status: 'online' },
  { label: 'UAHIS Chennai', status: 'syncing' },
  { label: 'UAHIS Hyderabad', status: 'offline' },
];

export function FederatedLearning() {
  return (
    <PageShell title="Federated Learning" description="Global AI synchronization and federated node visibility">
      <div className="grid gap-6 xl:grid-cols-[1.05fr_0.95fr]">
        <section className="space-y-6 rounded-[32px] border border-slate-800/80 bg-slate-950/85 p-6 shadow-glow">
          <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <p className="text-sm uppercase tracking-[0.35em] text-cyan-300/80">Federated network</p>
              <h2 className="mt-2 text-3xl font-semibold text-white">AI model synchronization map</h2>
            </div>
            <StatusChip label="8 nodes" tone="success" />
          </div>

          <div className="rounded-[28px] border border-slate-800/80 bg-slate-900/80 p-6">
            <div className="grid gap-4 sm:grid-cols-2">
              <div className="rounded-3xl bg-slate-950/80 p-4">
                <p className="text-sm text-slate-400">Gradient aggregation</p>
                <p className="mt-2 text-3xl font-semibold text-white">Active</p>
              </div>
              <div className="rounded-3xl bg-slate-950/80 p-4">
                <p className="text-sm text-slate-400">Privacy score</p>
                <p className="mt-2 text-3xl font-semibold text-white">0.98</p>
              </div>
            </div>
          </div>

          <div className="grid gap-4 lg:grid-cols-2">
            {nodes.map((node) => (
              <div key={node.label} className="rounded-[28px] border border-slate-800/80 bg-slate-900/80 p-5">
                <div className="flex items-center justify-between gap-3">
                  <div>
                    <p className="text-sm text-slate-400">{node.label}</p>
                    <p className="mt-2 text-lg font-semibold text-white">{node.status === 'syncing' ? 'Syncing' : node.status === 'offline' ? 'Offline' : 'Online'}</p>
                  </div>
                  <StatusChip label={node.status === 'offline' ? 'Offline' : node.status === 'syncing' ? 'Syncing' : 'Stable'} tone={node.status === 'offline' ? 'danger' : node.status === 'syncing' ? 'warning' : 'success'} />
                </div>
              </div>
            ))}
          </div>
        </section>

        <aside className="space-y-6">
          <div className="rounded-[32px] border border-slate-800/80 bg-slate-900/80 p-6 shadow-glow">
            <div className="flex items-center gap-3 text-cyan-300">
              <Globe2 className="h-5 w-5" />
              <p className="text-sm uppercase tracking-[0.35em]">Global sync status</p>
            </div>
            <div className="mt-6 space-y-4 rounded-3xl bg-slate-950/80 p-4 text-slate-300">
              <p>Training round completed with 0.3% model drift.</p>
              <p>Privacy-preserving weights aggregated across federated clients.</p>
            </div>
          </div>
          <div className="rounded-[32px] border border-slate-800/80 bg-slate-950/85 p-6 shadow-glow">
            <div className="flex items-center gap-3 text-slate-200">
              <Wifi className="h-5 w-5 text-cyan-300" />
              <p className="text-sm uppercase tracking-[0.35em]">Connectivity</p>
            </div>
            <div className="mt-6 grid gap-4">
              <div className="rounded-3xl bg-slate-900/80 p-4">
                <p className="text-sm text-slate-400">Model update</p>
                <p className="mt-2 text-white">Last sync 1m ago</p>
              </div>
              <div className="rounded-3xl bg-slate-900/80 p-4">
                <p className="text-sm text-slate-400">Policy rollout</p>
                <p className="mt-2 text-white">3 nodes pending approval</p>
              </div>
            </div>
          </div>
        </aside>
      </div>
    </PageShell>
  );
}
