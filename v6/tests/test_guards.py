from app.security.guards import redact_secrets

def test_redacts_groq_key():
    assert "gsk_" not in redact_secrets("token gsk_abcdefghijklmnopqrstuvwxyz123456")

def test_redacts_password():
    assert "secret123" not in redact_secrets("password=secret123")
