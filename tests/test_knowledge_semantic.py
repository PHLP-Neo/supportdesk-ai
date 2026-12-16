from threading import Event

from backend import knowledge_semantic as semantic


def test_embedding_timeout_keeps_slot_until_worker_finishes(tmp_path, monkeypatch):
    entered = Event()
    release = Event()

    def block(*args):
        entered.set()
        release.wait(5)
        return [(0, 0.9)]

    monkeypatch.setattr(semantic, "_rank", block)
    args = (tmp_path, "signature", 1, tmp_path, "test", 3)
    try:
        assert semantic.rank_with_deadline(*args, timeout=0.02) is None
        assert entered.wait(2)
        assert semantic.rank_with_deadline(*args, timeout=1) is None
    finally:
        release.set()
        semantic._pending.result(timeout=2)
    assert semantic.rank_with_deadline(*args, timeout=1) == [(0, 0.9)]
