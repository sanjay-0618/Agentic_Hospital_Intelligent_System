import { ShieldCheck, SlidersHorizontal, BookOpen, Eye } from 'lucide-react';
import { PageShell } from '../components/layout/PageShell';
import { StatusChip } from '../components/cards/StatusChip';

const auditItems = [
  { time: '08:12', event: 'Consent accepted for patient P-1002', status: 'success' },
  { time: '08:07', event: 'Model decision explained for triage rule', status: 'success' },
  { time: '08:02', event: 'Audit review pending for ABHA sync', status: 'warning' },
];

export function ComplianceExplainability() {
  return (
    <PageShell title="Compliance & Explainability" description="Audit logs, decision traceability and governance insights">
      <div className="grid gap-6 xl:grid-cols-[1.15fr_0.85fr]">
        <section className="space-y-6 rounded-[32px] border border-slate-800/80 bg-slate-950/85 p-6 shadow-glow">
          <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <p className="text-sm uppercase tracking-[0.35em] text-cyan-300/80">Governance center</p>
              <h2 className="mt-2 text-3xl font-semibold text-white">Explainable AI and audit management</h2>
            </div>
            <StatusChip label="Compliance active" tone="success" />
          </div>

          <div className="rounded-[28px] border border-slate-800/80 bg-slate-900/80 p-6">
            <div className="flex items-center gap-3 text-cyan-300">
              <ShieldCheck className="h-5 w-5" />
              <p className="text-sm uppercase tracking-[0.35em]">Audit log</p>
            </div>
            <div className="mt-6 space-y-4">
              {auditItems.map((item) => (
                <div key={item.time} className="grid gap-2 rounded-3xl border border-slate-800/80 bg-slate-950/80 p-4 sm:grid-cols-[0.8fr_0.2fr]">
                  <div>
                    <p className="text-sm text-slate-400">{item.event}</p>
                    <p className="mt-2 text-xs uppercase tracking-[0.25em] text-slate-500">{item.time}</p>
                  </div>
                  <StatusChip label={item.status === 'success' ? 'Cleared' : 'Review'} tone={item.status === 'success' ? 'success' : 'warning'} />
                </div>
              ))}
            </div>
          </div>
        </section>

        <aside className="space-y-6">
          <div className="rounded-[32px] border border-slate-800/80 bg-slate-900/80 p-6 shadow-glow">
            <div className="flex items-center gap-3 text-cyan-300">
              <SlidersHorizontal className="h-5 w-5" />
              <p className="text-sm uppercase tracking-[0.35em]">Decision trace</p>
            </div>
            <div className="mt-6 rounded-3xl bg-slate-950/80 p-4 text-slate-300">
              <p className="text-sm">Patient triage recommendation was generated at 08:04 with explainability score 0.87 and evidence trace linked.</p>
            </div>
          </div>
          <div className="rounded-[32px] border border-slate-800/80 bg-slate-950/85 p-6 shadow-glow">
            <div className="flex items-center gap-3 text-white">
              <Eye className="h-5 w-5 text-cyan-300" />
              <p className="text-sm uppercase tracking-[0.35em]">Data protection</p>
            </div>
            <div className="mt-5 space-y-3 rounded-3xl bg-slate-900/80 p-4 text-slate-300">
              <p>DPDP and privacy checks are enforced for every federated model update.</p>
              <p>Consent flags are attached to ABHA records and audit metadata.</p>
            </div>
          </div>
        </aside>
      </div>
    </PageShell>
  );
}
