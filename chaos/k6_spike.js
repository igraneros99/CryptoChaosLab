import http from 'k6/http';
import crypto from 'k6/crypto';
import encoding from 'k6/encoding';
import { check, sleep } from 'k6';

const BASE = __ENV.BASE_URL || 'http://localhost:8088';
const VUS = Number(__ENV.VUS || 100);
const JWT_SECRET = __ENV.JWT_SECRET || 'dev-only-secret-change-me-0123456789abcdef0123456789';

export const options = {
  scenarios: {
    spike: {
      executor: 'shared-iterations',
      vus: VUS,
      iterations: VUS,
      maxDuration: '2m',
    },
  },
  thresholds: {
    http_req_failed: ['rate<0.40'],
    http_req_duration: ['p(99)<2000'],
  },
};

function makeJwt(sub) {
  const header = encoding.b64encode(JSON.stringify({ alg: 'HS256', typ: 'JWT' }), 'rawurl');
  const payload = encoding.b64encode(JSON.stringify({ sub }), 'rawurl');
  const sig = crypto.hmac('sha256', JWT_SECRET, `${header}.${payload}`, 'base64rawurl');
  return `${header}.${payload}.${sig}`;
}

export function setup() {
  const owner = `k6-spike-${Date.now()}`;
  const create = http.post(
    `${BASE}/v1/accounts`,
    JSON.stringify({ owner_id: owner, asset: 'BTC', account_type: 'USER', balance: '100' }),
    { headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${makeJwt(owner)}` } }
  );
  check(create, { 'account created': (r) => r.status === 201 });
  const acctId = create.json('id');
  const idemKey = `k6-spike-${acctId}`;
  return { acctId, owner, idemKey };
}

export default function (data) {
  const headers = {
    'Content-Type': 'application/json',
    'Idempotency-Key': data.idemKey,
    Authorization: `Bearer ${makeJwt(data.owner)}`,
  };
  let res;
  for (let attempt = 0; attempt < 30; attempt++) {
    res = http.post(
      `${BASE}/v1/transactions`,
      JSON.stringify({ tx_type: 'WITHDRAWAL', account_id: data.acctId, amount: '1.00' }),
      { headers, timeout: '10s' }
    );
    if (res.status === 200) break;
    if (res.status === 429) { sleep(Math.min(1.0 + attempt * 1.5, 8.0)); continue; }
    break;
  }
  check(res, { 'settled 200': (r) => r.status === 200 });
}
