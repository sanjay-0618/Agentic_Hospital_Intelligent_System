import { Route, Routes } from 'react-router-dom';
import { Sidebar } from './components/layout/Sidebar';
import { Topbar } from './components/layout/Topbar';
import { Dashboard } from './pages/Dashboard';
import { AppointmentBooking } from './pages/AppointmentBooking';
import { PatientRecords } from './pages/PatientRecords';
import { ClinicalDialogue } from './pages/ClinicalDialogue';
import { EmergencyTriage } from './pages/EmergencyTriage';
import { WorkflowOrchestration } from './pages/WorkflowOrchestration';
import { OperationsOptimization } from './pages/OperationsOptimization';
import { AgentMonitoring } from './pages/AgentMonitoring';
import { ComplianceExplainability } from './pages/ComplianceExplainability';
import { HospitalMonitoring } from './pages/HospitalMonitoring';
import { FederatedLearning } from './pages/FederatedLearning';
import { NotFound } from './pages/NotFound';

function App() {
  return (
    <div className="min-h-screen bg-[radial-gradient(circle_at_top,_rgba(56,189,248,0.12),_transparent_35%),linear-gradient(180deg,_#020617_0%,_#06122a_100%)] text-slate-100">
      <div className="flex min-h-screen overflow-hidden">
        <Sidebar />
        <div className="flex-1">
          <Topbar />
          <Routes>
            <Route path="/" element={<Dashboard />} />
            <Route path="/appointment" element={<AppointmentBooking />} />
            <Route path="/patients" element={<PatientRecords />} />
            <Route path="/clinical" element={<ClinicalDialogue />} />
            <Route path="/triage" element={<EmergencyTriage />} />
            <Route path="/workflow" element={<WorkflowOrchestration />} />
            <Route path="/operations" element={<OperationsOptimization />} />
            <Route path="/agents" element={<AgentMonitoring />} />
            <Route path="/compliance" element={<ComplianceExplainability />} />
            <Route path="/monitoring" element={<HospitalMonitoring />} />
            <Route path="/federated" element={<FederatedLearning />} />
            <Route path="*" element={<NotFound />} />
          </Routes>
        </div>
      </div>
    </div>
  );
}

export default App;
