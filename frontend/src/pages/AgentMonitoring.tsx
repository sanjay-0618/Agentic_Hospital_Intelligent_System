import { useMemo } from 'react';
import { Activity, Cpu, Layers, MessageCircle } from 'lucide-react';
import { PageShell } from '../components/layout/PageShell';
import { StatusChip } from '../components/cards/StatusChip';

const agents = [
  { id: 'A-01', title: 'Triage Agent', task: 'Scoring incoming ER cases', status: 'online', health: 92, latency: 78, confidence: 89 },
  { id: 'A-02', title: 'Intake Agent', task: 'Capturing patient triage data', status: 'online', health: 96, latency: 62, confidence: 94 },
  { id: 'A-03', title: 'Compliance Agent', task: 'Monitoring consent events', status: 'warning', health: 76, latency: 120, confidence: 81 },
  { id: 'A-04', title: 'FL Coordinator', task: 'Federated synchronization', status: 'online', health: 87, latency: 89, confidence: 91 },
];

export function AgentMonitoring() {
  const statusMap = useMemo(
    () => ({ online: 'success', warning: 'warning', offline: 'danger', idle: 'neutral' as const }),
    [],
  );

  return (
    <PageShell title="AI Agent Monitoring" description="Health, latency and reasoning telemetry for every active agent">
      <div className="grid gap-6">
        <section className="rounded-[32px] border border-slate-800/80 bg-slate-950/85 p-6 shadow-glow">
          <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <p className="text-sm uppercase tracking-[0.35em] text-cyan-300/80">Agent status</p>
              <h2 className="mt-2 text-3xl font-semibold text-white">AI telemetry control panel</h2>
            </div>
            <StatusChip label="15 agents" tone="success" />
          </div>

          <div className="mt-6 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            {agents.map((agent) => (
              <div key={agent.id} className="rounded-[28px] border border-slate-800/80 bg-slate-900/80 p-5 shadow-[0_0_0_1px_rgba(56,189,248,0.08)]">
                <div className="flex items-center justify-between gap-3">
                  <div>
                    <p className="text-sm text-slate-400">{agent.title}</p>
                    <p className="mt-2 text-lg font-semibold text-white">{agent.task}</p>
                  </div>
                  <StatusChip label={agent.status} tone={statusMap[agent.status]} />
                </div>
                <div className="mt-5 space-y-3 text-sm text-slate-300">
                  <p>Health: {agent.health}%</p>
                  <p>Latency: {agent.latency} ms</p>
                  <p>Confidence: {agent.confidence}%</p>
                </div>
              </div>
            ))}
          </div>
        </section>

        <section className="grid gap-6 xl:grid-cols-[0.7fr_0.3fr]">
          <div className="rounded-[32px] border border-slate-800/80 bg-slate-950/85 p-6 shadow-glow">
            <div className="flex items-center gap-3 text-cyan-300">
              <Layers className="h-5 w-5" />
              <p className="text-sm uppercase tracking-[0.35em]">Workflow stage</p>
            </div>
            <div className="mt-6 grid gap-4">
              {['Intake', 'Triage', 'Documentation', 'Compliance', 'FL Sync'].map((step, idx) => (
                <div key={step} className="flex items-center justify-between rounded-3xl bg-slate-900/80 p-4">
                  <div>
                    <p className="text-sm text-slate-400">Stage {idx + 1}</p>
                    <p className="mt-1 text-white">{step}</p>
                  </div>
                  <StatusChip label={idx < 4 ? 'Active' : 'Queued'} tone={idx < 4 ? 'success' : 'neutral'} />
                </div>
              ))}
            </div>
          </div>

          <div className="rounded-[32px] border border-slate-800/80 bg-slate-900/80 p-6 shadow-glow">
            <div className="flex items-center gap-3 text-cyan-300">
              <MessageCircle className="h-5 w-5" />
              <p className="text-sm uppercase tracking-[0.35em]">Streaming logs</p>
            </div>
            <div className="mt-6 space-y-3 rounded-3xl bg-slate-950/80 p-4 text-slate-300">
              <p>[08:04:12] Triage Agent completed priority scoring for case #C-024.</p>
              <p>[08:04:06] Compliance Agent verified consent record for P-1003.</p>
              <p>[08:03:58] Federated sync updated model weights across 8 nodes.</p>
            </div>
          </div>
        </section>
      </div>
    </PageShell>
  );
}
