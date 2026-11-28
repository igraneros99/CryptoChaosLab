import http from 'k6/http';
import { check } from 'k6';
import { sleep } from 'k6';

const BASE = __ENV.BASE_URL || 'http://localhost:8000';
const VUS = Number(__ENV.VUS || 100);
const DURATION = __ENV.DURATION || '20s';
const P99 = Number(__ENV.P99_MS || 150);
const MAX_ERRORS = Number(__ENV.MAX_ERRORS || 0.02);

export const options = {
  scenarios: {
    load: { executor: 'constant-vus', vus: VUS, duration: DURATION },
  },
  thresholds: {
    http_req_duration: [`p(99)<${P99}`],
    http_req_failed: [`rate<${MAX_ERRORS}`],
  },
};

export default function () {
  const res = http.get(`${BASE}/health/live`, { timeout: '5s' });
  check(res, { 'status 200': (r) => r.status === 200 });
  sleep(0.5);
}
