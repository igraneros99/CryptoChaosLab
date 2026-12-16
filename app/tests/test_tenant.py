import jwt

SECRET = "dev-only-secret-change-me-0123456789abcdef0123456789"


def make_token(tenant=None, sub="alice"):
    payload = {"sub": sub}
    if tenant is not None:
        payload["tenant_id"] = tenant
    return jwt.encode(payload, SECRET, algorithm="HS256")


def test_models_have_tenant_id_column():
    from app.models import Account, JournalTransaction, LedgerEntry, OutboxEvent
    for model in (Account, JournalTransaction, LedgerEntry, OutboxEvent):
        assert "tenant_id" in model.__table__.columns
        assert model.__table__.columns["tenant_id"].nullable is False


def test_default_tenant_in_claims():
    from app.main import get_current_tenant
    token = make_token()
    assert get_current_tenant(f"Bearer {token}") == "default"


def test_tenant_claim_overrides_default():
    from app.main import get_current_tenant
    token = make_token(tenant="acme")
    assert get_current_tenant(f"Bearer {token}") == "acme"
