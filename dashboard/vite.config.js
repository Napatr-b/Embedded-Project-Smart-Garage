import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';
import { parkingHandler } from './server/parking.js';
import { snapshotHandler } from './server/snapshot.js';
import { readingsHandler } from './server/readings.js';

function mountParkingApi(server) {
  const env = loadEnv(server.config.mode, server.config.envDir, ['PARKING_', 'SUPABASE_']);
  const routes = {
    '/api/parking': parkingHandler(env, { local: true }),
    '/api/snapshot': snapshotHandler(env, { local: true }),
    '/api/readings': readingsHandler(env, { local: true }),
  };
  server.middlewares.use((req, res, next) => {
    const handle = routes[req.url?.split('?')[0]];
    return handle ? handle(req, res) : next();
  });
}

export default defineConfig({
  plugins: [react(), {
    name: 'smart-garage-parking',
    configureServer: mountParkingApi,
    configurePreviewServer: mountParkingApi,
  }],
  server: { watch: { ignored: ['**/docs/**', '**/tmp/**'] } },
});
