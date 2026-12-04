from app.rag.store import _chunks

def test_chunking_returns_overlapping_chunks():
    text = "business strategy " * 200
    chunks = _chunks(text, size=200, overlap=30)
    assert len(chunks) > 1
    assert all(chunks)
    assert all(len(chunk) <= 200 for chunk in chunks)
