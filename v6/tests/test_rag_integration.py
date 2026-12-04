from app.rag import store


def test_text_document_ingestion_and_scoped_retrieval(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DATA_DIR", tmp_path)
    monkeypatch.setattr(store, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "knowledge.sqlite3")

    content = b"Dealer onboarding policy: all new dealers must complete identity verification and credit review before activation."
    uploaded = store.ingest_file("dealer_policy.txt", content)
    assert uploaded["status"] == "indexed"
    assert uploaded["chunks_indexed"] >= 1

    results = store.retrieve("dealer identity verification", [uploaded["document_id"]])
    assert results
    assert results[0]["filename"] == "dealer_policy.txt"
    assert "identity verification" in results[0]["content"]
    assert store.retrieve("dealer identity verification", ["not-a-real-document-id"]) == []


def test_ingestion_rejects_unsupported_and_empty_files():
    import pytest
    with pytest.raises(ValueError, match="Unsupported file type"):
        store.ingest_file("payload.exe", b"not executable")
    with pytest.raises(ValueError, match="empty"):
        store.ingest_file("empty.txt", b"")
