export type ModuleNav = {
  id: string;
  title: string;
  description: string;
  route: string;
  metric: string;
  status: 'active' | 'idle' | 'alert';
  icon: string;
};

export type AppointmentSlot = {
  id: string;
  time: string;
  status: 'available' | 'booked' | 'pending';
};

export type Appointment = {
  id: string;
  patientName: string;
  department: string;
  doctor: string;
  date: string;
  time: string;
  status: 'confirmed' | 'pending' | 'canceled';
};

export type PatientRecord = {
  id: string;
  name: string;
  phone: string;
  age: number;
  gender: string;
  abhaId?: string;
  lastVisit: string;
  condition: string;
  riskLevel: 'low' | 'medium' | 'high';
};

export type SystemMetric = {
  title: string;
  value: string;
  delta: string;
  trend: 'up' | 'down' | 'steady';
};

export type AgentSummary = {
  id: string;
  title: string;
  task: string;
  status: 'online' | 'idle' | 'warning' | 'offline';
  health: number;
  latencyMs: number;
  confidence: number;
};
