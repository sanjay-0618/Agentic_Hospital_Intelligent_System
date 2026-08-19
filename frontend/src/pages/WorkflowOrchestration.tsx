import React from 'react';
import { PageShell } from '../components/layout/PageShell';
import ReactFlow, { Background, Controls, MiniMap, Node, Edge } from 'reactflow';
import { useMemo } from 'react';
import { StatusChip } from '../components/cards/StatusChip';

const nodes: Node[] = [
  { id: '1', type: 'default', data: { label: 'Patient Intake' }, position: { x: 50, y: 20 }, style: { borderRadius: 24, padding: 18, background: '#071525', border: '1px solid rgba(56,189,248,0.2)' } },
  { id: '2', type: 'default', data: { label: 'Triage Engine' }, position: { x: 300, y: 20 }, style: { borderRadius: 24, padding: 18, background: '#071525', border: '1px solid rgba(56,189,248,0.2)' } },
  { id: '3', type: 'default', data: { label: 'Clinical Docs' }, position: { x: 550, y: 20 }, style: { borderRadius: 24, padding: 18, background: '#071525', border: '1px solid rgba(56,189,248,0.2)' } },
  { id: '4', type: 'default', data: { label: 'Bed Allocation' }, position: { x: 300, y: 180 }, style: { borderRadius: 24, padding: 18, background: '#071525', border: '1px solid rgba(56,189,248,0.2)' } },
  { id: '5', type: 'default', data: { label: 'Compliance' }, position: { x: 750, y: 180 }, style: { borderRadius: 24, padding: 18, background: '#071525', border: '1px solid rgba(56,189,248,0.2)' } },
  { id: '6', type: 'default', data: { label: 'Federated Sync' }, position: { x: 950, y: 20 }, style: { borderRadius: 24, padding: 18, background: '#071525', border: '1px solid rgba(56,189,248,0.2)' } },
];

const edges: Edge[] = [
  { id: 'e1-2', source: '1', target: '2', animated: true, style: { stroke: '#38bdf8' } },
  { id: 'e2-3', source: '2', target: '3', animated: true, style: { stroke: '#38bdf8' } },
  { id: 'e2-4', source: '2', target: '4', animated: false, style: { stroke: '#94a3b8', strokeDasharray: '4 8' } },
  { id: 'e3-5', source: '3', target: '5', animated: true, style: { stroke: '#22c55e' } },
  { id: 'e5-6', source: '5', target: '6', animated: true, style: { stroke: '#38bdf8' } },
];

export function WorkflowOrchestration() {
  const summaryItems = useMemo(
    () => [
      { label: 'Pipelines active', value: '17' },
      { label: 'Agents engaged', value: '12' },
      { label: 'Human overrides', value: '3' },
      { label: 'Errors', value: '1' },
    ],
    [],
  );

  return (
    <PageShell title="Workflow Orchestration" description="Visual multi-agent workflow with dynamic execution tracking">
      <div className="grid gap-6 xl:grid-cols-[1.1fr_0.9fr]">
        <section className="rounded-[32px] border border-slate-800/80 bg-slate-950/85 p-6 shadow-glow">
          <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <p className="text-sm uppercase tracking-[0.35em] text-cyan-300/80">Live graph</p>
              <h2 className="mt-2 text-3xl font-semibold text-white">Agent workflow execution map</h2>
            </div>
            <StatusChip label="Streaming" tone="success" />
          </div>
          <div className="mt-6 h-[580px] rounded-[32px] border border-slate-800/80 bg-slate-900/80 p-4">
            <ReactFlow nodes={nodes} edges={edges} fitView attributionPosition="bottom-left">
              <Background gap={16} size={1} color="#1e293b" />
              <Controls />
              <MiniMap nodeStrokeColor={() => '#38bdf8'} nodeColor={() => '#0f172a'} />
            </ReactFlow>
          </div>
        </section>

        <aside className="space-y-6 rounded-[32px] border border-slate-800/80 bg-slate-950/85 p-6 shadow-glow">
          <div>
            <p className="text-sm uppercase tracking-[0.35em] text-cyan-300/80">Workflow health</p>
            <div className="mt-4 grid gap-4">
              {summaryItems.map((item) => (
                <div key={item.label} className="rounded-3xl border border-slate-800/80 bg-slate-900/80 px-4 py-5">
                  <p className="text-sm text-slate-400">{item.label}</p>
                  <p className="mt-2 text-2xl font-semibold text-white">{item.value}</p>
                </div>
              ))}
            </div>
          </div>

          <div className="rounded-[28px] border border-slate-800/80 bg-slate-900/80 p-5">
            <p className="text-sm uppercase tracking-[0.35em] text-white/70">Execution details</p>
            <div className="mt-4 space-y-4">
              <div className="rounded-3xl bg-slate-950/80 p-4">
                <p className="text-sm text-slate-300">Agent</p>
                <p className="mt-2 font-semibold text-white">Triage Engine</p>
                <p className="mt-2 text-sm text-slate-400">Last update 6s ago. No failures detected.</p>
              </div>
              <div className="rounded-3xl bg-slate-950/80 p-4">
                <p className="text-sm text-slate-300">Flow</p>
                <p className="mt-2 font-semibold text-white">Patient Intake → Documentation → Compliance</p>
                <p className="mt-2 text-sm text-slate-400">Auto reroute triggered by urgent admission case.</p>
              </div>
            </div>
          </div>
        </aside>
      </div>
    </PageShell>
  );
}
