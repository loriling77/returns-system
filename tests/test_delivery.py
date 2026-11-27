from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from desk import demo, store
from desk.extract import extract


def test_racing_delivery_records_one_request(tmp_path):
    path = tmp_path / "racing.sqlite"
    order, message = demo.example(demo.SCENARIOS[1])
    extraction = extract(message, "offline")
    db = store.connect(path)
    store.init(db)
    store.put_order(db, order)
    barrier = Barrier(2)

    def deliver():
        connection = store.connect(path)
        try:
            barrier.wait(timeout=4)
            return store.ingest(connection, message, extraction)
        finally:
            connection.close()

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            a, b = [pool.submit(deliver) for _ in range(2)]
            assert a.result() == b.result()
        assert len(store.cases(db)) == 1
        assert len(store.outbox(db)) == 1
        assert len(store.cases(db)[0]["thread"]) == 1
    finally:
        db.close()
