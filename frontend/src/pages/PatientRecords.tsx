import { useMemo, useState } from 'react';
import { Search, UploadCloud, Clock3 } from 'lucide-react';
import { PageShell } from '../components/layout/PageShell';
import { StatusChip } from '../components/cards/StatusChip';
import { PatientRecord } from '../lib/types';

const patientsData: PatientRecord[] = [
  { id: 'P-1001', name: 'Aarav Kumar', phone: '9876543210', age: 38, gender: 'Male', abhaId: 'ABHA-001', lastVisit: '2026-04-22', condition: 'Hypertension', riskLevel: 'medium' },
  { id: 'P-1002', name: 'Diya Mehra', phone: '9123456780', age: 29, gender: 'Female', abhaId: 'ABHA-003', lastVisit: '2026-04-29', condition: 'Asthma', riskLevel: 'low' },
  { id: 'P-1003', name: 'Rohan Iyer', phone: '9988776655', age: 52, gender: 'Male', abhaId: 'ABHA-009', lastVisit: '2026-05-01', condition: 'Diabetes', riskLevel: 'high' },
];

export function PatientRecords() {
  const [query, setQuery] = useState('');
  const filtered = useMemo(
    () => patientsData.filter((patient) => patient.name.toLowerCase().includes(query.toLowerCase()) || patient.phone.includes(query)),
    [query],
  );

  return (
    <PageShell title="Patient Database" description="Patient records, ABHA sync and live medical history">
      <div className="grid gap-6 xl:grid-cols-[1.25fr_0.75fr]">
        <section className="space-y-6 rounded-[32px] border border-slate-800/80 bg-slate-950/85 p-6 shadow-glow">
          <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <p className="text-sm uppercase tracking-[0.35em] text-cyan-300/80">Patient management</p>
              <h2 className="mt-2 text-3xl font-semibold text-white">Dynamic medical records platform</h2>
            </div>
            <div className="relative max-w-md">
              <Search className="pointer-events-none absolute left-4 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" />
              <input
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="Search patient name, phone or ABHA"
                className="w-full rounded-3xl border border-slate-800/90 bg-slate-950/80 py-4 pl-12 pr-5 text-slate-100 outline-none focus:border-cyan-400"
              />
            </div>
          </div>

          <div className="rounded-[28px] border border-slate-800/80 bg-slate-900/80 p-6">
            <div className="grid gap-4">
              {filtered.map((patient) => (
                <div key={patient.id} className="grid gap-4 rounded-3xl border border-slate-800/70 bg-slate-950/80 p-5 sm:grid-cols-[1.3fr_0.9fr_0.9fr_0.6fr]">
                  <div>
                    <p className="text-sm text-slate-400">{patient.name}</p>
                    <p className="mt-1 text-base font-semibold text-white">{patient.condition}</p>
                    <p className="mt-1 text-sm text-slate-500">ABHA {patient.abhaId}</p>
                  </div>
                  <div>
                    <p className="text-sm text-slate-400">Last visit</p>
                    <p className="mt-1 text-white">{patient.lastVisit}</p>
                  </div>
                  <div>
                    <p className="text-sm text-slate-400">Phone</p>
                    <p className="mt-1 text-white">{patient.phone}</p>
                  </div>
                  <StatusChip label={patient.riskLevel.toUpperCase()} tone={patient.riskLevel === 'high' ? 'danger' : patient.riskLevel === 'medium' ? 'warning' : 'success'} />
                </div>
              ))}
            </div>
          </div>
        </section>

        <aside className="space-y-6">
          <div className="rounded-[32px] border border-slate-800/80 bg-slate-950/85 p-6 shadow-glow">
            <div className="flex items-center gap-3 text-cyan-300">
              <UploadCloud className="h-5 w-5" />
              <p className="text-sm uppercase tracking-[0.35em]">Medical timeline</p>
            </div>
            <div className="mt-6 space-y-4 rounded-[28px] border border-slate-800/80 bg-slate-900/80 p-5">
              <div className="space-y-1">
                <p className="text-sm text-slate-400">Last record update</p>
                <p className="text-lg font-semibold text-white">Rohan Iyer — 3 new diagnostic notes</p>
              </div>
              <div className="grid gap-3">
                <div className="rounded-3xl bg-slate-950/80 p-4">
                  <p className="text-sm text-cyan-300">18:20</p>
                  <p className="mt-2 text-slate-200">Uploaded new lab report and summary from doctor review.</p>
                </div>
                <div className="rounded-3xl bg-slate-950/80 p-4">
                  <p className="text-sm text-cyan-300">14:05</p>
                  <p className="mt-2 text-slate-200">ABHA identity validation completed.</p>
                </div>
              </div>
            </div>
          </div>
          <div className="rounded-[32px] border border-slate-800/80 bg-slate-900/80 p-6 shadow-glow">
            <div className="flex items-center justify-between gap-3">
              <div>
                <p className="text-sm uppercase tracking-[0.35em] text-cyan-300/80">Live sync</p>
                <h3 className="mt-2 text-xl font-semibold text-white">Realtime patient state</h3>
              </div>
              <StatusChip label="Connected" tone="success" />
            </div>
            <div className="mt-5 space-y-3 rounded-3xl border border-slate-800/80 bg-slate-950/80 p-4">
              <div className="flex items-center justify-between text-sm text-slate-400">
                <span>Updated now</span>
                <span>Pulse 82</span>
              </div>
              <div className="h-2 rounded-full bg-slate-800/80">
                <div className="h-full w-4/5 rounded-full bg-cyan-400" />
              </div>
            </div>
          </div>
        </aside>
      </div>
    </PageShell>
  );
}
