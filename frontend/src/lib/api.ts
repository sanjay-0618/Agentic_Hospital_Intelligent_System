import { Appointment, AppointmentSlot, PatientRecord, SystemMetric } from './types';

const API_BASE = import.meta.env.VITE_API_BASE || 'http://localhost:8000';

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

async function fetchJson<T>(input: RequestInfo, init?: RequestInit, retries = 2): Promise<T> {
  try {
    const response = await fetch(`${API_BASE}${input}`, {
      headers: { 'Content-Type': 'application/json' },
      ...init,
    });
    if (!response.ok) {
      const body = await response.text();
      throw new Error(`${response.status} ${response.statusText}: ${body}`);
    }
    return await response.json();
  } catch (error) {
    if (retries > 0) {
      await sleep(350);
      return fetchJson(input, init, retries - 1);
    }
    throw error;
  }
}

export const hospitalApi = {
  getDoctorAvailability: async (doctorId: string, date: string): Promise<{ free_slots: AppointmentSlot[] }> =>
    fetchJson(`/doctor/availability?doctor_id=${encodeURIComponent(doctorId)}&date=${encodeURIComponent(date)}`),

  findPatientByPhone: async (phone: string): Promise<PatientRecord> => fetchJson(`/patient/${encodeURIComponent(phone)}`),

  searchPatients: async (query: string): Promise<PatientRecord[]> => {
    const response = await fetchJson<{ patients: PatientRecord[] }>(`/patient/search?query=${encodeURIComponent(query)}`);
    return response.patients;
  },

  confirmBooking: async (payload: {
    patient_id: string;
    doctor_id: string;
    slot_id: string;
    chief_complaint: string;
    department: string;
    urgency_level: string;
    visit_type: string;
  }): Promise<{ success: boolean; appointment_id: string }> =>
    fetchJson('/booking/confirm', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  getLiveMetrics: async (): Promise<SystemMetric[]> =>
    fetchJson('/dashboard/metrics').catch(() => [
      { title: 'Total Patients', value: '1,842', delta: '+5.2%', trend: 'up' },
      { title: 'ICU Occupancy', value: '87%', delta: '+1.1%', trend: 'up' },
      { title: 'Emergency Load', value: '23 active', delta: '-0.8%', trend: 'down' },
      { title: 'Live Agents', value: '15', delta: '+3', trend: 'steady' },
    ]),
};
