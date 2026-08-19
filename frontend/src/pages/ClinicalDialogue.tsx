import { useState } from 'react';
import { ArrowRight, FileText, MessageSquare, Mic2, Repeat } from 'lucide-react';
import { PageShell } from '../components/layout/PageShell';
import { StatusChip } from '../components/cards/StatusChip';

const initialTurns = [
  { role: 'doctor', label: 'Doctor', message: 'Please describe your current symptoms and pain level.' },
  { role: 'patient', label: 'Patient', message: 'I have chest tightness and shortness of breath since this morning.' },
];

export function ClinicalDialogue() {
  const [turns, setTurns] = useState(initialTurns);
  const [currentRole, setCurrentRole] = useState<'doctor' | 'patient' | 'nurse'>('doctor');
  const [currentMessage, setCurrentMessage] = useState('');

  const addTurn = () => {
    if (!currentMessage.trim()) return;
    setTurns((prev) => [...prev, { role: currentRole, label: currentRole.charAt(0).toUpperCase() + currentRole.slice(1), message: currentMessage }]);
    setCurrentMessage('');
  };

  return (
    <PageShell title="Clinical Dialogue" description="Structured doctor-patient conversation capture with AI insights">
      <div className="grid gap-6 xl:grid-cols-[1.2fr_0.8fr]">
        <section className="space-y-6 rounded-[32px] border border-slate-800/80 bg-slate-950/85 p-6 shadow-glow">
          <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <p className="text-sm uppercase tracking-[0.35em] text-cyan-300/80">Clinical workflow</p>
              <h2 className="mt-2 text-3xl font-semibold text-white">Doctor-patient conversation pipeline</h2>
            </div>
            <StatusChip label="Transcript live" tone="success" />
          </div>

          <div className="space-y-4 rounded-[28px] border border-slate-800/80 bg-slate-900/80 p-5">
            {turns.map((turn, index) => (
              <div key={`${turn.role}-${index}`} className={`rounded-3xl p-4 ${turn.role === 'doctor' ? 'bg-cyan-500/10' : turn.role === 'patient' ? 'bg-slate-950/70' : 'bg-amber-500/10'}`}>
                <div className="flex items-center justify-between gap-3">
                  <div>
                    <p className="text-xs uppercase tracking-[0.32em] text-slate-400">{turn.label}</p>
                    <p className="mt-1 text-sm text-slate-200">{turn.role === 'doctor' ? 'Clinical prompt' : turn.role === 'patient' ? 'Patient reply' : 'Nurse note'}</p>
                  </div>
                  <span className="text-xs text-slate-400">{index === turns.length - 1 ? 'latest' : `turn ${index + 1}`}</span>
                </div>
                <p className="mt-4 text-base leading-7 text-slate-100">{turn.message}</p>
              </div>
            ))}
          </div>

          <div className="rounded-[28px] border border-slate-800/80 bg-slate-900/80 p-5">
            <div className="grid gap-4 sm:grid-cols-[1.2fr_0.8fr]">
              <div className="space-y-3">
                <label className="text-sm font-medium text-slate-200">Select speaker</label>
                <select value={currentRole} onChange={(event) => setCurrentRole(event.target.value as any)} className="w-full rounded-3xl border border-slate-800/90 bg-slate-950/80 p-4 text-slate-100 outline-none">
                  <option value="doctor">Doctor</option>
                  <option value="patient">Patient</option>
                  <option value="nurse">Nurse</option>
                </select>
              </div>
              <div className="space-y-3">
                <label className="text-sm font-medium text-slate-200">Add entry</label>
                <textarea
                  rows={4}
                  value={currentMessage}
                  onChange={(event) => setCurrentMessage(event.target.value)}
                  className="w-full rounded-3xl border border-slate-800/90 bg-slate-950/80 p-4 text-slate-100 outline-none"
                  placeholder="Enter structured clinical dialogue..."
                />
              </div>
            </div>
            <button onClick={addTurn} className="mt-4 inline-flex items-center gap-2 rounded-3xl bg-cyan-500 px-5 py-3 text-sm font-semibold text-slate-950 transition hover:bg-cyan-400">
              <MessageSquare className="h-4 w-4" /> Add turn
            </button>
          </div>
        </section>

        <aside className="space-y-6">
          <div className="rounded-[32px] border border-slate-800/80 bg-slate-950/85 p-6 shadow-glow">
            <div className="flex items-center gap-3 text-cyan-300">
              <FileText className="h-5 w-5" />
              <p className="text-sm uppercase tracking-[0.35em]">Transcript preview</p>
            </div>
            <div className="mt-6 space-y-4 rounded-[28px] border border-slate-800/80 bg-slate-900/80 p-5 text-slate-300">
              <p className="text-sm">Doctor: Summarized history and chief complaint extracted.</p>
              <p className="text-sm">Patient: Symptom duration, pain scale and context preserved.</p>
              <p className="text-sm">AI: Generated annotated clinical notes and risk indicators.</p>
            </div>
          </div>
          <div className="rounded-[32px] border border-slate-800/80 bg-slate-900/80 p-6 shadow-glow">
            <div className="flex items-center justify-between gap-3">
              <div>
                <p className="text-sm uppercase tracking-[0.35em] text-cyan-300/80">SOAP output</p>
                <h3 className="mt-2 text-xl font-semibold text-white">AI-generated clinical summary</h3>
              </div>
              <StatusChip label="Confidence 92%" tone="success" />
            </div>
            <div className="mt-5 space-y-3 rounded-3xl bg-slate-950/80 p-4 text-slate-300">
              <p><strong>Subjective:</strong> Chest tightness, dyspnea, onset 4 hours.</p>
              <p><strong>Objective:</strong> HR 110, BP 150/94, SpO₂ 94%, respiratory distress.</p>
              <p><strong>Assessment:</strong> Suspected acute coronary syndrome, high-risk triage.</p>
              <p><strong>Plan:</strong> ECG, troponin labs, admit to monitored bed, cardiology consult.</p>
            </div>
          </div>
          <div className="rounded-[32px] border border-slate-800/80 bg-slate-950/85 p-6 shadow-glow">
            <div className="flex items-center gap-3 text-slate-200">
              <Mic2 className="h-5 w-5 text-cyan-300" />
              <p className="text-sm uppercase tracking-[0.35em]">Clinical extraction</p>
            </div>
            <p className="mt-4 text-slate-400">ICD-11 suggestions, entity extraction, and evidence references are available for every dialogue turn.</p>
            <button className="mt-5 inline-flex w-full items-center justify-center gap-2 rounded-3xl bg-slate-900/80 px-5 py-3 text-sm font-semibold text-white transition hover:bg-slate-800">
              <ArrowRight className="h-4 w-4" /> Review analysis
            </button>
          </div>
        </aside>
      </div>
    </PageShell>
  );
}
