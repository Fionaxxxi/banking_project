def test_worker_runtime_can_import_data_persistence(monkeypatch):
    """Docker PYTHONPATH parity: the independent worker must resolve storage."""
    import storage.document_store

    assert storage.document_store is not None
