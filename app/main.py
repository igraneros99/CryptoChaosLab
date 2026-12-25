import json
import logging
import os
import threading
import time
import uuid
from decimal import Decimal

import jwt
import redis
from fastapi import Depends, FastAPI, Header, HTTPException, Security
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.security import HTTPBearer
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from pydantic import BaseModel, Field, model_validator
from redis.sentinel import Sentinel
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app import ledger
from app.models import Account, Base, JournalTransaction
from app.ratelimit import RateLimiter as _RateLimiter
from app.tracing import current_traceparent, init_tracing, tracer
from app.ui import render_page
from app.ui import router as ui_router

logger = logging.getLogger(__name__)

JWT_ALGORITHM = "HS256"
JWT_ISSUER = os.getenv("JWT_ISSUER")
JWT_AUDIENCE = os.getenv("JWT_AUDIENCE")
if os.getenv("ENV", "dev").lower() == "prod" and (not JWT_ISSUER or not JWT_AUDIENCE):
    raise RuntimeError("ENV=prod requires JWT_ISSUER and JWT_AUDIENCE to be set (non-empty)")

_SENTINEL_NAME = os.getenv("REDIS_SENTINEL_NAME", "mymaster")
_sentinel_client = None
_redis_master = None


def _sentinel_hosts():
    raw = os.getenv("REDIS_SENTINEL_HOSTS", "ccl-redis-sentinel-1:26379,ccl-redis-sentinel-2:26379,ccl-redis-sentinel-3:26379")
    return [(h.strip().split(":")[0], int(h.strip().split(":")[1])) for h in raw.split(",") if h.strip()]


_redis_lock = threading.Lock()


def get_redis(force_refresh: bool = False):
    """Thread-safe lazy discovery of Redis master via Sentinel."""
    global _sentinel_client, _redis_master
    with _redis_lock:
        if force_refresh or _redis_master is None:
            _sentinel_client = Sentinel(
                _sentinel_hosts(),
                socket_timeout=1.5,
                socket_connect_timeout=1.5,
            )
            _redis_master = _sentinel_client.master_for(
                _SENTINEL_NAME,
                socket_timeout=2.0,
                socket_connect_timeout=1.5,
            )
        return _redis_master


def _jwt_secret():
    secret = os.getenv("JWT_SECRET")
    if secret:
        return secret
    if os.getenv("ENV", "dev").lower() == "prod":
        raise HTTPException(500, "JWT_SECRET environment variable is not configured")
    return "dev-only-secret-change-me-0123456789abcdef0123456789"


def get_current_payload(authorization: str | None = Header(None)):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "missing bearer token")
    try:
        payload = jwt.decode(
            authorization[len("Bearer "):],
            _jwt_secret(),
            algorithms=[JWT_ALGORITHM],
            issuer=JWT_ISSUER if JWT_ISSUER else None,
            audience=JWT_AUDIENCE if JWT_AUDIENCE else None,
        )
        if not payload.get("sub"):
            raise HTTPException(401, "invalid token: missing sub")
        return payload
    except jwt.PyJWTError:
        raise HTTPException(401, "invalid token")


def get_current_user(authorization: str | None = Header(None)):
    return get_current_payload(authorization)["sub"]


def get_current_tenant(authorization: str | None = Header(None)):
    return get_current_payload(authorization).get("tenant_id", "default")


DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./ledger.db")
if DATABASE_URL.startswith("sqlite"):
    engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
else:
    engine = create_engine(DATABASE_URL, pool_size=5, max_overflow=10, pool_recycle=60, connect_args={"prepare_threshold": None})

for _attempt in range(30):
    try:
        Base.metadata.create_all(engine)
        break
    except Exception as exc:
        logger.warning("create_all attempt %d failed: %s", _attempt + 1, exc)
        time.sleep(2)
else:
    logger.warning("create_all: DB not reachable after 30 attempts; skipping (will retry at request time)")
TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def rebind_engine(url=None):
    """Recreate engine/session bound to a fresh URL (used by test conftests)."""
    global engine, TestingSessionLocal
    url = url or os.getenv("DATABASE_URL", "sqlite:///./ledger.db")
    if url.startswith("sqlite"):
        engine = create_engine(url, connect_args={"check_same_thread": False})
    else:
        engine = create_engine(url, pool_size=5, max_overflow=10, pool_recycle=60, connect_args={"prepare_threshold": None})
    Base.metadata.create_all(engine)
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


REQUEST_COUNT = Counter("api_requests_total", "Total requests", ["method", "path", "status"])
ERROR_COUNT = Counter("api_errors_total", "Total errors", ["type"])
WORKER_ENQUEUE_ERRORS = Counter("worker_enqueue_errors_total", "Settlement queue enqueue errors")
REQUEST_LATENCY = Histogram("api_request_duration_seconds", "API request latency", ["method", "path"], buckets=(0.005,0.01,0.025,0.05,0.1,0.25,0.5,1,2.5,5))


def get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


init_tracing(os.getenv("OTEL_SERVICE_NAME", "crypto-ledger-api"))

_bearer_scheme = HTTPBearer(auto_error=False, description="HS256 JWT bearer token")
_v1_dependencies = [Security(_bearer_scheme)]

app = FastAPI(title="Crypto Ledger API", strict_content_type=False)

# CORS: env-configurable. Empty/unset CORS_ORIGINS => same-origin only (no cross-origin headers).
_cors_origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]
if _cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins,
        allow_credentials=("*" not in _cors_origins),
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "Traceparent"],
    )


_orig_openapi = app.openapi


def _openapi_with_bearer():
    spec = _orig_openapi()
    spec.setdefault("components", {}).setdefault("securitySchemes", {})["HTTPBearer"] = {
        "type": "http",
        "scheme": "bearer",
        "bearerFormat": "JWT",
        "description": "HS256 JWT",
    }
    return spec


app.openapi = _openapi_with_bearer




def _sanitize_detail(obj):
    if isinstance(obj, bytes):
        return obj.decode("utf-8", errors="replace")
    if isinstance(obj, float) and obj != obj:
        return "NaN"
    if isinstance(obj, Decimal):
        return str(obj)
    if isinstance(obj, dict):
        return {k: _sanitize_detail(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize_detail(v) for v in obj]
    return obj


@app.exception_handler(RequestValidationError)
async def _validation_error_handler(request, exc):
    return JSONResponse(status_code=422, content={"detail": _sanitize_detail(exc.errors())})


@app.middleware("http")
async def add_security_headers(request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline' https://unpkg.com; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; "
        "frame-ancestors 'none'"
    )
    response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


@app.middleware("http")
async def trace_requests(request, call_next):
    from app.tracing import extract_context
    ctx = extract_context(request.headers.get("traceparent"))
    with tracer("crypto-ledger-api").start_as_current_span(f"HTTP {request.method} {request.url.path}", context=ctx):
        return await call_next(request)



_rate_limiter = _RateLimiter()

@app.middleware("http")
async def rate_limit(request, call_next):
    path = request.url.path
    if path.startswith("/health") or path == "/metrics":
        return await call_next(request)
    tenant = "default"
    try:
        auth = request.headers.get("authorization")
        if auth and auth.startswith("Bearer "):
            payload = jwt.decode(auth[len("Bearer "):], _jwt_secret(), algorithms=[JWT_ALGORITHM], issuer=JWT_ISSUER if JWT_ISSUER else None, audience=JWT_AUDIENCE if JWT_AUDIENCE else None)
            tenant = payload.get("tenant_id", "default")
    except Exception as exc:
        logger.info("rate-limit token decode failed, using default tenant: %s", exc)
    try:
        result = _rate_limiter.check(tenant)
    except redis.RedisError:
        return await call_next(request)
    headers = {
        "X-RateLimit-Limit": str(result["limit"]),
        "X-RateLimit-Remaining": str(result["remaining"]),
        "X-RateLimit-Reset": str(result["reset"]),
    }
    if not result["allowed"]:
        headers["Retry-After"] = str(result["retry_after"])
        return JSONResponse(status_code=429, content={"detail": "rate limit exceeded"}, headers=headers)
    response = await call_next(request)
    for k, v in headers.items():
        response.headers[k] = v
    return response


@app.middleware("http")
async def count_requests(request, call_next):
    import time as _time
    _t0 = _time.perf_counter()
    response = await call_next(request)
    REQUEST_LATENCY.labels(method=request.method, path=request.url.path).observe(_time.perf_counter() - _t0)
    REQUEST_COUNT.labels(method=request.method, path=request.url.path, status=response.status_code).inc()
    return response



class AccountIn(BaseModel):
    owner_id: str
    asset: str = "BTC"
    account_type: str = "USER"
    balance: Decimal = Decimal(0)

    @model_validator(mode="after")
    def _balance_finite(self):
        if not self.balance.is_finite():
            raise ValueError("balance must be a finite number")
        return self


class AccountOut(BaseModel):
    id: uuid.UUID
    owner_id: str
    asset: str
    account_type: str
    balance: Decimal
    version: int


class TxnIn(BaseModel):
    tx_type: str = "DEPOSIT"
    account_id: uuid.UUID
    to_account_id: uuid.UUID | None = None
    amount: Decimal = Field(gt=0)
    fee_amount: Decimal | None = None

    @model_validator(mode="after")
    def _amounts_finite(self):
        if not self.amount.is_finite():
            raise ValueError("amount must be a finite number")
        if self.fee_amount is not None and not self.fee_amount.is_finite():
            raise ValueError("fee_amount must be a finite number")
        return self


class TxnOut(BaseModel):
    id: uuid.UUID
    idempotency_key: str
    tx_type: str
    status: str
    created_at: str


def _acct_out(a: Account) -> AccountOut:
    return AccountOut(
        id=a.id, owner_id=a.owner_id, asset=a.asset.value,
        account_type=a.account_type.value, balance=a.balance, version=a.version,
    )


def _txn_out(t: JournalTransaction) -> TxnOut:
    return TxnOut(
        id=t.id, idempotency_key=t.idempotency_key, tx_type=t.tx_type.value,
        status=t.status.value, created_at=t.created_at.isoformat() if t.created_at else "",
    )


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.get("/health/live")
def live():
    return {"status": "alive"}


@app.get("/health/ready")
def ready(db: Session = Depends(get_db)):
    db.execute(text("SELECT 1"))
    try:
        get_redis().ping()
        redis_status = "ok"
    except redis.RedisError as e:
        redis_status = f"degraded: {e}"
    return {"status": "ready", "redis": redis_status}


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post("/v1/accounts", status_code=201, dependencies=_v1_dependencies)
def create_account(payload: AccountIn, db: Session = Depends(get_db), owner_id: str = Depends(get_current_user),
                   tenant_id: str = Depends(get_current_tenant)):
    if payload.owner_id != owner_id:
        raise HTTPException(403, "owner_id mismatch with token")
    try:
        asset = payload.asset.upper()
        acct = Account(owner_id=payload.owner_id, asset=asset, account_type=payload.account_type.upper(),
                       balance=Decimal(payload.balance), version=0, tenant_id=tenant_id)
        db.add(acct)
        db.commit()
        db.refresh(acct)
        return _acct_out(acct)
    except HTTPException:
        raise
    except Exception as e:
        ERROR_COUNT.labels(type="create_account").inc()
        raise HTTPException(400, str(e))


@app.post("/v1/transactions", dependencies=_v1_dependencies)
def create_transaction(
    payload: TxnIn,
    idempotency_key: str = Header(alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    owner_id: str = Depends(get_current_user),
    tenant_id: str = Depends(get_current_tenant),
):
    tx_type = payload.tx_type.upper()
    scoped_key = f"{tenant_id}:{owner_id}:{idempotency_key}"
    acct = db.get(Account, payload.account_id)
    if acct and acct.tenant_id != tenant_id:
        raise HTTPException(404, "account not found")
    if not acct:
        raise HTTPException(404, "account not found")
    if acct.owner_id != owner_id:
        raise HTTPException(403, "forbidden")
    if tx_type == "SWAP":
        if not payload.to_account_id:
            raise HTTPException(400, "to_account_id required for SWAP")
        to_acct = db.get(Account, payload.to_account_id)
        if to_acct and to_acct.tenant_id != tenant_id:
            to_acct = None
        if not to_acct:
            raise HTTPException(404, "to_account not found")
        if to_acct.owner_id != owner_id:
            raise HTTPException(403, "forbidden")
    try:
        if tx_type == "DEPOSIT":
            txn = ledger.deposit(db, scoped_key, payload.account_id, payload.amount, owner_id, tenant_id)
        elif tx_type == "WITHDRAWAL":
            txn = ledger.withdraw(db, scoped_key, payload.account_id, payload.amount, tenant_id)
        elif tx_type == "SWAP":
            if not payload.to_account_id:
                raise ledger.LedgerError("to_account_id required for SWAP")
            txn = ledger.swap(
                db, scoped_key, payload.account_id, payload.to_account_id,
                payload.amount, payload.fee_amount, tenant_id,
            )
        else:
            raise ledger.LedgerError(f"unknown tx_type {tx_type}")
        payload_job = json.dumps({"tx_id": str(txn.id), "tx_type": tx_type, "owner_id": owner_id, "traceparent": current_traceparent()})
        queue_name = os.getenv("SETTLEMENT_QUEUE", "settlement_queue")
        try:
            get_redis().rpush(queue_name, payload_job)
        except redis.RedisError:
            try:
                get_redis(force_refresh=True).rpush(queue_name, payload_job)
            except redis.RedisError:
                WORKER_ENQUEUE_ERRORS.inc()
        return _txn_out(txn)
    except ledger.InsufficientFunds as e:
        ERROR_COUNT.labels(type="insufficient_funds").inc()
        raise HTTPException(422, str(e))
    except ledger.InvariantViolation as e:
        ERROR_COUNT.labels(type="invariant").inc()
        raise HTTPException(500, str(e))
    except ledger.LedgerError as e:
        ERROR_COUNT.labels(type="ledger_error").inc()
        raise HTTPException(400, str(e))


@app.get("/v1/accounts/{account_id}", dependencies=_v1_dependencies)
def get_account(account_id: uuid.UUID, db: Session = Depends(get_db), owner_id: str = Depends(get_current_user),
                tenant_id: str = Depends(get_current_tenant)):
    acct = db.get(Account, account_id)
    if not acct or acct.tenant_id != tenant_id:
        raise HTTPException(404, "account not found")
    if acct.owner_id != owner_id:
        raise HTTPException(403, "forbidden")
    return _acct_out(acct)


@app.get("/v1/transactions/{tx_id}", dependencies=_v1_dependencies)
def get_transaction(tx_id: uuid.UUID, db: Session = Depends(get_db), owner_id: str = Depends(get_current_user),
                    tenant_id: str = Depends(get_current_tenant)):
    txn = db.get(JournalTransaction, tx_id)
    if not txn or txn.tenant_id != tenant_id:
        raise HTTPException(404, "transaction not found")
    owners = {e.account.owner_id for e in txn.entries if e.account and e.account.account_type.value != "FEE_POOL"}
    if not owners or owner_id not in owners:
        raise HTTPException(403, "forbidden")
    return _txn_out(txn)



class ReconcileOut(BaseModel):
    owner_id: str
    offchain_total_wei: str
    onchain_total_wei: str
    onchain_drift: str
    status: str
    settlement_count: int


@app.get("/v1/reconcile/onchain", response_model=ReconcileOut, dependencies=_v1_dependencies)
def reconcile_onchain(
    db: Session = Depends(get_db),
    owner_id: str = Depends(get_current_user),
    tenant_id: str = Depends(get_current_tenant),
):
    import os

    from app.models import OnChainSettlement

    rows = (
        db.query(OnChainSettlement)
        .filter(
            OnChainSettlement.owner_id == owner_id,
            OnChainSettlement.tenant_id == tenant_id,
        )
        .all()
    )
    onchain_total = sum((Decimal(str(r.amount_wei)) for r in rows), Decimal(0))

    rpc_url = os.getenv("EVM_RPC_URL")
    live_onchain = None
    if rpc_url:
        try:
            from app.onchain import LedgerVaultClient
            live_onchain = LedgerVaultClient(rpc_url, auto_deploy=False).vault_state()
        except Exception as exc:
            logger.warning("live onchain state unavailable, falling back to settled rows: %s", exc)
            live_onchain = None
    # Reconcile against live on-chain totals when available.
    if live_onchain:
        live_onchain_wei = Decimal(live_onchain["vault_balance_wei"])
    else:
        live_onchain_wei = onchain_total

    # Off-chain settled amount: sum of largest absolute entry per transaction owned by owner.
    offchain_total = Decimal(0)
    txn_txs = (
        db.query(JournalTransaction)
        .join(JournalTransaction.entries)
        .filter(JournalTransaction.tenant_id == tenant_id)
        .all()
    )
    seen = set()
    for txn in txn_txs:
        if txn.id in seen:
            continue
        owners = {e.account.owner_id for e in txn.entries if e.account and e.account.account_type.value != "FEE_POOL"}
        if owner_id not in owners:
            continue
        seen.add(txn.id)
        amounts = [abs(Decimal(str(e.amount))) for e in txn.entries]
        if amounts:
            offchain_total += max(amounts)
    # Convert offchain decimal amount to wei (1e18).
    offchain_wei = (offchain_total * Decimal(10**18)).quantize(Decimal("1"))
    # Live on-chain source of truth when available.
    onchain_total_wei = live_onchain_wei
    drift = abs(offchain_wei - onchain_total_wei)
    status = "OK" if drift == 0 else "MISMATCH"
    return ReconcileOut(
        owner_id=owner_id,
        offchain_total_wei=str(offchain_wei),
        onchain_total_wei=str(onchain_total_wei),
        onchain_drift=str(drift),
        status=status,
        settlement_count=len(rows),
    )



app.include_router(ui_router)


@app.get("/", response_class=HTMLResponse)
def wallet_home():
    return HTMLResponse(render_page())
