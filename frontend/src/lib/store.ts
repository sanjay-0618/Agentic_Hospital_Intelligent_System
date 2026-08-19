import { create } from 'zustand';
import { AgentSummary, Appointment, ModuleNav, PatientRecord, SystemMetric } from './types';

type State = {
  activeModule: string;
  modules: ModuleNav[];
  metrics: SystemMetric[];
  appointments: Appointment[];
  patients: PatientRecord[];
  agents: AgentSummary[];
  setActiveModule: (id: string) => void;
  updateMetrics: (metrics: SystemMetric[]) => void;
  setAppointments: (items: Appointment[]) => void;
  setPatients: (items: PatientRecord[]) => void;
  setAgents: (items: AgentSummary[]) => void;
};

export const useHospitalStore = create<State>((set) => ({
  activeModule: 'dashboard',
  modules: [
    {
      id: 'appointment',
      title: 'Appointment Management',
      description: 'AI-driven scheduling and priority booking.',
      route: '/appointment',
      metric: '74% fill rate',
      status: 'active',
      icon: 'CalendarDays',
    },
    {
      id: 'patient',
      title: 'Patient Intake',
      description: 'Patient records, history, and ABHA sync.',
      route: '/patients',
      metric: '1.2k profiles',
      status: 'active',
      icon: 'UserSquare',
    },
    {
      id: 'clinical',
      title: 'Clinical Documentation',
      description: 'Structured SOAP and diagnostic capture.',
      route: '/clinical',
      metric: '88% automation',
      status: 'active',
      icon: 'FileText',
    },
    {
      id: 'triage',
      title: 'Emergency Triage',
      description: 'RL-powered risk triage and ICU routing.',
      route: '/triage',
      metric: '96ms latency',
      status: 'alert',
      icon: 'Activity',
    },
    {
      id: 'workflow',
      title: 'Workflow Orchestration',
      description: 'Live agent DAG and execution tracking.',
      route: '/workflow',
      metric: '23 pipelines',
      status: 'active',
      icon: 'Cog',
    },
    {
      id: 'operations',
      title: 'Operations Optimization',
      description: 'Bed, staff and queue intelligence.',
      route: '/operations',
      metric: '72% efficiency',
      status: 'idle',
      icon: 'TrendingUp',
    },
    {
      id: 'federated',
      title: 'Federated Learning',
      description: 'Secure model sync across sites.',
      route: '/federated',
      metric: '8 nodes online',
      status: 'active',
      icon: 'Globe2',
    },
    {
      id: 'compliance',
      title: 'Compliance & Explainability',
      description: 'Audit, consent and traceability.',
      route: '/compliance',
      metric: '12 reviews pending',
      status: 'idle',
      icon: 'ShieldCheck',
    },
    {
      id: 'monitoring',
      title: 'Hospital Monitoring',
      description: 'Live operation room for commanding hospital state.',
      route: '/monitoring',
      metric: 'Realtime sync',
      status: 'active',
      icon: 'Clock4',
    },
    {
      id: 'agents',
      title: 'AI Agent Monitoring',
      description: 'Health, latency and task telemetry.',
      route: '/agents',
      metric: '15 agents',
      status: 'active',
      icon: 'Cpu',
    },
  ],
  metrics: [
    { title: 'Total Patients', value: '1,842', delta: '+5.2%', trend: 'up' },
    { title: 'ICU Occupancy', value: '87%', delta: '+1.1%', trend: 'up' },
    { title: 'Emergency Load', value: '23 active', delta: '-0.8%', trend: 'down' },
    { title: 'Live Agents', value: '15', delta: '+3', trend: 'steady' },
  ],
  appointments: [],
  patients: [],
  agents: [],
  setActiveModule: (id) => set({ activeModule: id }),
  updateMetrics: (newMetrics) => set({ metrics: newMetrics }),
  setAppointments: (items) => set({ appointments: items }),
  setPatients: (items) => set({ patients: items }),
  setAgents: (items) => set({ agents: items }),
}));
