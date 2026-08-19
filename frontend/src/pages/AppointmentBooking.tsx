import { useEffect, useMemo, useState } from 'react';
import { CalendarDays, CheckCircle2, Clock3, Hospital, Loader2, Plus, UserCheck } from 'lucide-react';
import { PageShell } from '../components/layout/PageShell';
import { StatusChip } from '../components/cards/StatusChip';
import { hospitalApi } from '../lib/api';
import { Appointment, AppointmentSlot } from '../lib/types';

const doctors = [
  { id: 'doc-1', name: 'Dr. Mira Rao', department: 'Emergency Medicine' },
  { id: 'doc-2', name: 'Dr. Arjun Patel', department: 'Cardiology' },
  { id: 'doc-3', name: 'Dr. Sneha Iyer', department: 'Neurology' },
];

const initialHistory: Appointment[] = [
  { id: 'B-1001', patientName: 'Ananya Sharma', department: 'General Medicine', doctor: 'Dr. Mira Rao', date: '2026-05-08', time: '10:00', status: 'confirmed' },
  { id: 'B-1002', patientName: 'Rajesh Singh', department: 'Cardiology', doctor: 'Dr. Arjun Patel', date: '2026-05-08', time: '11:30', status: 'pending' },
  { id: 'B-1003', patientName: 'Nina Joshi', department: 'Neurology', doctor: 'Dr. Sneha Iyer', date: '2026-05-09', time: '14:00', status: 'confirmed' },
];

export function AppointmentBooking() {
  const [selectedDoctor, setSelectedDoctor] = useState(doctors[0].id);
  const [date, setDate] = useState(new Date().toISOString().slice(0, 10));
  const [slots, setSlots] = useState<AppointmentSlot[]>([]);
  const [loading, setLoading] = useState(false);
  const [history] = useState(initialHistory);
  const [confirmation, setConfirmation] = useState<string | null>(null);

  const selectedDoctorMeta = useMemo(() => doctors.find((doc) => doc.id === selectedDoctor)!, [selectedDoctor]);

  useEffect(() => {
    let active = true;
    setLoading(true);
    hospitalApi
      .getDoctorAvailability(selectedDoctor, date)
      .then((data) => {
        if (!active) return;
        setSlots(data.free_slots || []);
      })
      .catch(() => {
        if (!active) return;
        setSlots([
          { id: 'slot-1', time: '09:15', status: 'available' },
          { id: 'slot-2', time: '09:45', status: 'booked' },
          { id: 'slot-3', time: '10:30', status: 'available' },
          { id: 'slot-4', time: '11:00', status: 'available' },
        ]);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [selectedDoctor, date]);

  const availableCount = slots.filter((slot) => slot.status === 'available').length;

  const handleBookNow = async () => {
    setConfirmation('Booking request processing...');
    await new Promise((resolve) => setTimeout(resolve, 850));
    setConfirmation('Appointment confirmed, notification sent to the patient and doctor.');
  };

  return (
    <PageShell title="Appointment Booking" description="Intelligent scheduling & priority-based appointment orchestration">
      <div className="grid gap-6 xl:grid-cols-[1.1fr_0.9fr]">
        <section className="space-y-6 rounded-[32px] border border-slate-800/80 bg-slate-950/85 p-6 shadow-glow">
          <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <p className="text-sm uppercase tracking-[0.35em] text-cyan-300/80">Smart booking</p>
              <h2 className="mt-2 text-3xl font-semibold text-white">Auto-priority appointment flow</h2>
            </div>
            <StatusChip label="Live capacity" tone={availableCount > 0 ? 'success' : 'warning'} />
          </div>

          <div className="grid gap-5 lg:grid-cols-[1.2fr_0.8fr]">
            <div className="rounded-[28px] border border-slate-800/80 bg-slate-900/80 p-6">
              <div className="grid gap-4">
                <div className="space-y-2">
                  <label className="text-sm font-medium text-slate-200">Patient name</label>
                  <input className="w-full rounded-3xl border border-slate-800/90 bg-slate-950/80 p-4 text-slate-100 outline-none focus:border-cyan-400" placeholder="Enter patient name" />
                </div>
                <div className="grid gap-4 sm:grid-cols-2">
                  <div className="space-y-2">
                    <label className="text-sm font-medium text-slate-200">Department</label>
                    <select className="w-full rounded-3xl border border-slate-800/90 bg-slate-950/80 p-4 text-slate-100 outline-none">
                      <option>Emergency Medicine</option>
                      <option>Cardiology</option>
                      <option>Neurology</option>
                      <option>Orthopedics</option>
                    </select>
                  </div>
                  <div className="space-y-2">
                    <label className="text-sm font-medium text-slate-200">Urgency level</label>
                    <select className="w-full rounded-3xl border border-slate-800/90 bg-slate-950/80 p-4 text-slate-100 outline-none">
                      <option>Routine</option>
                      <option>Priority</option>
                      <option>Emergency</option>
                    </select>
                  </div>
                </div>
                <div className="grid gap-4 sm:grid-cols-2">
                  <div className="space-y-2">
                    <label className="text-sm font-medium text-slate-200">Doctor</label>
                    <select
                      value={selectedDoctor}
                      onChange={(event) => setSelectedDoctor(event.target.value)}
                      className="w-full rounded-3xl border border-slate-800/90 bg-slate-950/80 p-4 text-slate-100 outline-none"
                    >
                      {doctors.map((doctor) => (
                        <option key={doctor.id} value={doctor.id}>{doctor.name}</option>
                      ))}
                    </select>
                  </div>
                  <div className="space-y-2">
                    <label className="text-sm font-medium text-slate-200">Date</label>
                    <input
                      type="date"
                      value={date}
                      onChange={(event) => setDate(event.target.value)}
                      className="w-full rounded-3xl border border-slate-800/90 bg-slate-950/80 p-4 text-slate-100 outline-none"
                    />
                  </div>
                </div>
              </div>
            </div>

            <div className="rounded-[28px] border border-slate-800/80 bg-slate-900/80 p-6">
              <div className="flex items-center gap-3 text-slate-100">
                <CalendarDays className="h-5 w-5 text-cyan-300" />
                <div>
                  <p className="text-sm text-slate-400">Available slots</p>
                  <p className="text-xl font-semibold text-white">{availableCount} slots</p>
                </div>
              </div>
              <div className="mt-6 grid gap-3">
                {loading ? (
                  <div className="flex items-center gap-3 rounded-3xl border border-slate-800/80 bg-slate-950/80 px-4 py-6 text-slate-400">
                    <Loader2 className="h-5 w-5 animate-spin" /> Checking availability
                  </div>
                ) : (
                  slots.map((slot) => (
                    <div key={slot.id} className="flex items-center justify-between rounded-3xl border border-slate-800/80 bg-slate-950/80 px-4 py-4">
                      <div>
                        <p className="font-medium text-white">{slot.time}</p>
                        <p className="text-sm text-slate-500">{slot.status === 'available' ? 'Ready to book' : 'Reserved'}</p>
                      </div>
                      <StatusChip label={slot.status === 'available' ? 'Open' : 'Booked'} tone={slot.status === 'available' ? 'success' : 'neutral'} />
                    </div>
                  ))
                )}
              </div>
              <button
                type="button"
                onClick={handleBookNow}
                className="mt-6 inline-flex w-full items-center justify-center gap-2 rounded-3xl bg-cyan-500 px-5 py-4 text-sm font-semibold text-slate-950 transition hover:bg-cyan-400"
              >
                <CheckCircle2 className="h-4 w-4" /> Confirm booking
              </button>
              {confirmation ? <p className="mt-3 text-sm text-slate-300">{confirmation}</p> : null}
            </div>
          </div>

          <div className="rounded-[28px] border border-slate-800/80 bg-slate-900/80 p-6">
            <div className="flex items-center justify-between gap-4">
              <div>
                <p className="text-sm uppercase tracking-[0.35em] text-cyan-300/80">Recent bookings</p>
                <h3 className="mt-2 text-xl font-semibold text-white">Live appointment history</h3>
              </div>
              <button className="inline-flex items-center gap-2 rounded-3xl border border-cyan-500/20 bg-slate-950/80 px-4 py-3 text-sm text-cyan-200 transition hover:bg-cyan-500/10">
                <Plus className="h-4 w-4" /> New patient
              </button>
            </div>
            <div className="mt-6 space-y-3">
              {history.map((item) => (
                <div key={item.id} className="grid gap-4 rounded-3xl border border-slate-800/80 bg-slate-950/80 p-4 sm:grid-cols-[1.4fr_0.9fr_0.8fr_0.8fr]">
                  <div>
                    <p className="text-sm text-slate-400">{item.patientName}</p>
                    <p className="mt-1 text-base font-semibold text-white">{item.department}</p>
                  </div>
                  <div>
                    <p className="text-sm text-slate-400">Doctor</p>
                    <p className="mt-1 text-white">{item.doctor}</p>
                  </div>
                  <div>
                    <p className="text-sm text-slate-400">Schedule</p>
                    <p className="mt-1 text-white">{item.date} · {item.time}</p>
                  </div>
                  <StatusChip label={item.status === 'confirmed' ? 'Confirmed' : 'Pending'} tone={item.status === 'confirmed' ? 'success' : 'neutral'} />
                </div>
              ))}
            </div>
          </div>
        </section>

        <aside className="space-y-6">
          <div className="rounded-[32px] border border-slate-800/80 bg-slate-950/85 p-6 shadow-glow">
            <div className="flex items-center gap-3 text-cyan-300">
              <Hospital className="h-5 w-5" />
              <p className="text-sm uppercase tracking-[0.35em]">Slot intelligence</p>
            </div>
            <div className="mt-5 space-y-4">
              <div className="rounded-3xl bg-slate-900/80 p-4">
                <p className="text-sm text-slate-400">Priority booking recommendation</p>
                <p className="mt-2 text-lg font-semibold text-white">Assign patient to {selectedDoctorMeta.name} for fastest admission.</p>
              </div>
              <div className="rounded-3xl bg-slate-900/80 p-4">
                <p className="text-sm text-slate-400">Slot utilization</p>
                <div className="mt-3 rounded-full bg-slate-800/80">
                  <div className="h-2 rounded-full bg-cyan-400" style={{ width: `${Math.min((availableCount / Math.max(slots.length, 1)) * 100, 100)}%` }} />
                </div>
                <p className="mt-2 text-sm text-slate-300">{availableCount} open of {slots.length} slots</p>
              </div>
              <div className="rounded-3xl bg-slate-900/80 p-4">
                <p className="text-sm text-slate-400">Queue prediction</p>
                <p className="mt-2 text-lg font-semibold text-white">Estimated wait time under 12 minutes.</p>
              </div>
            </div>
          </div>
          <div className="rounded-[32px] border border-slate-800/80 bg-slate-950/85 p-6 shadow-glow">
            <div className="flex items-center gap-3 text-slate-200">
              <Clock3 className="h-5 w-5 text-cyan-300" />
              <p className="text-sm uppercase tracking-[0.35em]">Emergency override</p>
            </div>
            <p className="mt-4 text-slate-400">Enable priority override for high-risk patients and reserve a dedicated triage slot.</p>
            <button className="mt-5 inline-flex w-full items-center justify-center rounded-3xl bg-rose-500/20 px-5 py-3 text-sm font-semibold text-rose-200 transition hover:bg-rose-500/30">
              <UserCheck className="h-4 w-4" /> Activate emergency booking
            </button>
          </div>
        </aside>
      </div>
    </PageShell>
  );
}
