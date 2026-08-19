import { io } from 'socket.io-client';
import { useHospitalStore } from './store';

const SOCKET_URL = import.meta.env.VITE_SOCKET_BASE || 'http://localhost:8000';

export const connectHospitalSocket = () => {
  const socket = io(SOCKET_URL, {
    transports: ['websocket'],
    autoConnect: false,
  });

  const updateMetrics = useHospitalStore.getState().updateMetrics;

  socket.on('connect', () => {
    console.log('Hospital socket connected', socket.id);
  });

  socket.on('hospital.metrics', (payload) => {
    updateMetrics(payload.metrics);
  });

  socket.on('hospital.alert', (payload) => {
    console.log('Alert', payload);
  });

  socket.on('disconnect', () => {
    console.log('Hospital socket disconnected');
  });

  socket.connect();
  return socket;
};
