# UAHIS

## Unified Agentic Hospital Intelligence System

UAHIS is a layered hospital intelligence platform that combines agentic workflows, clinical assistance, emergency triage, hospital operations, compliance, explainability, and federated learning.

## Features

- Patient interaction, intake, records, doctor workflows, and appointment booking
- Clinical documentation and coding assistance
- Emergency triage with reinforcement-learning components
- Workflow orchestration and task management
- Bed allocation, queue optimization, and staff scheduling
- Consent governance, audit trails, and explainability
- Federated learning coordination and outcome feedback
- FastAPI backend with interactive API documentation
- React and Vite frontend dashboard

## Architecture

The backend is organized into seven layers:

1. **Layer 1: Patient Interaction**
2. **Layer 2: Clinical Intelligence**
3. **Layer 3: Emergency Triage**
4. **Layer 4: Workflow Orchestration**
5. **Layer 5: Operations Optimization**
6. **Layer 6: Compliance, Safety, and Explainability**
7. **Layer 7: Federated Learning and Data Flywheel**

## Project Structure

```text
uahis/
├── backend/
│   ├── main.py
│   ├── requirements.txt
│   ├── layer1/ ... layer7/
│   └── simulation/
└── frontend/
    ├── package.json
    └── src/
```

## Prerequisites

- Python 3.10 or newer
- Node.js 18 or newer
- npm
- Git

## Backend Setup

From the project root, create and activate a virtual environment:

### Windows PowerShell

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

Start the backend:

```powershell
python main.py
```

The backend will be available at:

- API: http://localhost:8000
- Swagger documentation: http://localhost:8000/docs
- ReDoc documentation: http://localhost:8000/redoc

The application creates and seeds its local database tables during startup.

## Frontend Setup

Open a second PowerShell terminal at the project root:

```powershell
cd frontend
npm install
npm run dev
```

Vite will print the local frontend URL, usually:

```text
http://localhost:5173
```

Useful frontend commands:

```powershell
npm run typecheck
npm run build
npm run preview
```

## Configuration and Secrets

Do not commit API keys, passwords, tokens, or real patient data. Store local secrets in a `.env` file. The root `.gitignore` excludes `.env` files and other local or generated files from Git.

Before using external AI or search services, review the relevant backend agent files and configure the environment variables expected by the selected service.

## Testing

Backend tests are located in `backend/` and can be run from the project root after installing the backend dependencies:

```powershell
python -m pytest backend
```

## Safety and Privacy

This project is intended for development and demonstration. It must not be used as a substitute for qualified clinical judgment or production medical infrastructure without appropriate validation, security controls, privacy protections, monitoring, and regulatory review.

Use synthetic or anonymized data for local development and testing.

## License

No license has been specified for this repository yet.
