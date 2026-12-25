import http from 'k6/http';
import crypto from 'k6/crypto';
import encoding from 'k6/encoding';
import { check, sleep } from 'k6';

const BASE = __ENV.BASE_URL || 'http://localhost:8000';
const VUS = Number(__ENV.VUS || 30);
const DURATION = __ENV.DURATION || '20s';
const P99 = Number(__ENV.P99_MS || 1200);
const MAX_ERRORS = Number(__ENV.MAX_ERRORS || 0.02);
const JWT_SECRET = __ENV.JWT_SECRET || 'dev-only-secret-change-me';

export const options = {
  scenarios: {
    load: { executor: 'constant-vus', vus: VUS, duration: DURATION },
  },
  thresholds: {
    http_req_duration: [`p(99)<${P99}`],
    http_req_failed: [`rate<${MAX_ERRORS}`],
  },
};

function makeJwt(sub) {
  const header = encoding.b64encode(JSON.stringify({ alg: 'HS256', typ: 'JWT' }), 'rawurl');
  const payload = encoding.b64encode(JSON.stringify({ sub }), 'rawurl');
  const sig = crypto.hmac('sha256', JWT_SECRET, `${header}.${payload}`, 'base64rawurl');
  return `${header}.${payload}.${sig}`;
}

export function setup() {
  const feeRes = http.post(
    `${BASE}/v1/accounts`,
    JSON.stringify({ owner_id: 'system', asset: 'BTC', account_type: 'FEE_POOL', balance: '1000000' }),
    { headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${makeJwt('system')}` } }
  );
  check(feeRes, { 'fee pool accepted': (r) => r.status === 201 || r.status === 400 });

  const accounts = [];
  for (let i = 0; i < VUS; i++) {
    const owner = `k6-trader-${i}-${Date.now()}`;
    const res = http.post(
      `${BASE}/v1/accounts`,
      JSON.stringify({ owner_id: owner, asset: 'BTC', account_type: 'USER', balance: '10000' }),
      { headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${makeJwt(owner)}` } }
    );
    check(res, { 'trader account created': (r) => r.status === 201 });
    accounts.push({ id: res.json('id'), owner });
  }
  return { accounts };
}

export default function (data) {
  const item = data.accounts[(__VU - 1) % data.accounts.length];
  const acctId = item.id;
  const idemKey = `k6-${__VU}-${__ITER}-${Date.now()}`;
  const isDeposit = __ITER % 2 === 0;
  const res = http.post(
    `${BASE}/v1/transactions`,
    JSON.stringify({
      tx_type: isDeposit ? 'DEPOSIT' : 'WITHDRAWAL',
      account_id: acctId,
      amount: '1.00',
    }),
    {
      headers: { 'Content-Type': 'application/json', 'Idempotency-Key': idemKey, Authorization: `Bearer ${makeJwt(item.owner)}` },
      timeout: '10s',
    }
  );
  check(res, { 'tx settled 200': (r) => r.status === 200 });
  sleep(0.2);
}
