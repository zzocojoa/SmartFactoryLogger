"""Bounded local image-ledger measurements with synthetic rows and JPEGs.

Run with Python 3.12 -I -B from v2_next. No equipment, server or production
paths are used. The temporary data is removed on exit; stdout is the result.
"""
from __future__ import annotations

import base64
import csv
import hashlib
import io
import json
import math
import os
from pathlib import Path
import shutil
import socket
import statistics
import sys
import tempfile
import threading
import time
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SOURCE))


def elapsed(start: int) -> float:
    return (time.perf_counter_ns() - start) / 1_000_000


def distribution(values: list[float]) -> dict:
    ordered = sorted(values)
    return dict(n=len(ordered), p50_ms=round(statistics.median(ordered), 3),
                p95_ms=round(ordered[math.ceil(len(ordered)*.95)-1], 3),
                p99_ms=round(ordered[math.ceil(len(ordered)*.99)-1], 3),
                max_ms=round(ordered[-1], 3))


def deny_network(*_args, **_kwargs):
    raise AssertionError('network disabled for this measurement')


def run(root: Path) -> dict:
    from backend.FacilityData import spot_image_segments as seg
    from backend.FacilityData.spot_image_fact import SpotImageCaptureWriter, SPOT_IMAGE_FACT_COLUMNS
    from backend.FacilityData.image_output_evidence import ImageOutputPublisher
    from backend.FacilityData.payload_native import engine
    from backend.FacilityData.persistence_trace import create_persistence_trace_writer

    # A synthetic uniform 32x24 JPEG, generated once with Pillow.
    jpeg = base64.b64decode(
        '/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0aHBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/'
        '2wBDAQkJCQwLDBgNDRgyIRwhMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjL/wAARCAAYACADASIAAhEBAxEB/'
        '8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2Jy'
        'ggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5'
        'usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcF'
        'BAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hp'
        'anN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/'
        '9oADAMBAAIRAxEAPwDy6iiivaPMCiiigAooooAKKKKAP//Z')
    day = '2026-12-18'

    def capture(n: int) -> dict:
        return dict(capture_id=f'spotimg_20261218T080000000000Z_{n:032x}', image_bytes=jpeg,
                    captured_at=1797580800.0+n, source_url='http://127.0.0.1/synthetic', source='upstream',
                    image_age_ms=0., link_checked_at=1797580800.0+n, observation_snapshot=None)

    seed = root/'seed'
    seed.mkdir()
    template = SpotImageCaptureWriter(seed, seed/'spot_images', retention_days=0).write_capture(**capture(0))

    def row(n: int) -> bytes:
        fact = dict(template)
        key = capture(n)['capture_id']
        fact['spot_image_capture_id'] = key
        fact['spot_image_path'] = f'spot_images/2026/12/18/{key}.jpg'
        out = io.StringIO(newline='')
        csv.DictWriter(out, fieldnames=SPOT_IMAGE_FACT_COLUMNS).writerow(fact)
        return out.getvalue().encode('utf-8')

    def fanout(sealed_count: int) -> dict:
        folder = root/f'fanout-{sealed_count}'
        folder.mkdir()
        photos = folder/'spot_images'
        photo_day = photos/'2026'/'12'/'18'
        photo_day.mkdir(parents=True)
        parts = []
        for n in range(sealed_count):
            name = seg._name(n)
            key = capture(n)['capture_id']
            payload = seg._HEADER + row(n)
            path = folder/name
            path.write_bytes(payload)
            (photo_day/f'{key}.jpg').write_bytes(jpeg)
            parts.append(seg.ImagePart(name, seg._stamp(path), 1, hashlib.sha256(payload).hexdigest(), key, key, day))
        parts.append(seg._reserve_header(folder, seg._name(sealed_count)))
        seg._publish(folder, photos, parts, None)
        open_ms, writes, close_ms = [], [], []
        # New IDs exceed the full sealed range. Any historical CSV scan in
        # the hot path is a regression for this normal acquisition workload.
        with patch.object(seg, '_utc_storage_day', return_value=day), patch.object(seg, '_rows', side_effect=AssertionError('historical scan')):
            for repeat in range(3):
                start = time.perf_counter_ns()
                with seg.image_segment_session(folder, photos) as session:
                    open_ms.append(elapsed(start))
                    held = len(session._leases.held)
                    unleased = len(session._unleased)
                    for n in range(sealed_count + repeat*20, sealed_count + (repeat+1)*20):
                        start = time.perf_counter_ns()
                        session.write_capture(**capture(n))
                        writes.append(elapsed(start))
                    start = time.perf_counter_ns()
                close_ms.append(elapsed(start))
        final = seg.closed_image_parts(folder)
        assert sum(part.rows for part in final) == sealed_count+60 and len(final) == sealed_count+1
        return dict(sealed=sealed_count, leases=held, unleased=unleased, old_bytes=sum(p.stamp[2] for p in parts[:-1]),
                    catalog_bytes=(folder/seg._CATALOG).stat().st_size, startup=distribution(open_ms),
                    append=distribution(writes), close=distribution(close_ms), final_rows=sealed_count+60,
                    historical_scans=0)

    def size_boundary() -> dict:
        folder = root/'size-boundary'
        folder.mkdir()
        photos = folder/'spot_images'
        path = folder/seg._name(0)
        limit = seg.SEGMENT_BYTE_LIMIT
        row_bytes = len(row(0))
        n = (limit-len(seg._HEADER))//row_bytes - 1
        with path.open('xb') as handle:
            handle.write(seg._HEADER)
            for index in range(n):
                handle.write(row(index))
            handle.flush()
            os.fsync(handle.fileno())
        old = SpotImageCaptureWriter(folder, photos, retention_days=0).manifest_snapshot('all')
        seg.prepare_legacy_image_parts(folder, photos, old)
        start = time.perf_counter_ns()
        with patch.object(seg, '_utc_storage_day', return_value=day), seg.image_segment_session(folder, photos) as session:
            startup_ms = elapsed(start)
            timings = []
            for index in range(n, n+8):
                previous = session.writer.fact_path
                start = time.perf_counter_ns()
                session.write_capture(**capture(index))
                timings.append(dict(ms=round(elapsed(start), 3), switched=session.writer.fact_path != previous))
                if timings[-1]['switched']:
                    break
            assert timings[-1]['switched']
        parts = seg.closed_image_parts(folder)
        assert len(parts) == 2 and sum(p.rows for p in parts) == n+len(timings)
        assert all(part.stamp[2] <= limit for part in parts)
        # The large synthetic history is a writer benchmark; JPEGs are only
        # produced for the newly appended rows. Validate bytes/count/ID ranges.
        with seg._validation_ids() as ids:
            for part in parts:
                checked = seg._inspect(folder/part.name, part.rows, part.sha256, ids)
                assert (checked.smallest, checked.largest, checked.rows) == (part.smallest, part.largest, part.rows)
        return dict(limit_bytes=limit, startup_ms=round(startup_ms, 3), rows=[part.rows for part in parts],
                    sizes=[part.stamp[2] for part in parts], append_and_rollover=timings)

    def evidence_boundary(trace_format: str, force_receipt: bool) -> dict:
        folder = root/f'receipt-boundary-{trace_format}-{force_receipt}'
        folder.mkdir()
        photos = folder/'spot_images'
        with patch.dict(os.environ, {'SFL_PERSISTENCE_TRACE_FORMAT': trace_format}):
            trace = create_persistence_trace_writer(folder/'trace', 'synthetic-image', stream='image', config_generation=0)
        publisher = ImageOutputPublisher(trace, threading.Lock(), threading.Event(), 'receipt-boundary')
        stop = threading.Event()
        errors = []

        def trace_worker():
            try:
                while not stop.wait(.01):
                    trace.flush(force=force_receipt and publisher.commit_requested())
                    publisher.acknowledge()
            except BaseException as error:
                errors.append(str(error))
                publisher.fail()
            finally:
                if publisher.snapshot()['all_outputs_committed']:
                    if not trace.seal():
                        errors.append('trace seal failed')
                if not trace.release_resources():
                    errors.append('trace owner release failed')

        worker = threading.Thread(target=trace_worker)
        worker.start()
        try:
            with patch.object(seg, '_utc_storage_day', return_value=day) as clock:
                writer = seg.QueuedImageWriter(folder, photos, evidence_wait_seconds=5.)
                timings = []
                try:
                    for n in range(3):
                        clock.return_value = f'2026-12-{18+n}'
                        args = capture(n)
                        destinations = (('image_fact', str(folder/seg._name(0))), ('image_jpeg', str(photos)))
                        intent = publisher.intent(args['capture_id'], 1, destinations)
                        intent.claim(args['capture_id'], 1, destinations)
                        publisher.accept(intent)
                        attempt = publisher.attempt(intent, hashlib.sha256(jpeg).digest())
                        writer.prepare_output(publisher)
                        start = time.perf_counter_ns()
                        writer.write_capture(**args, on_output=attempt.data)
                        timings.append(round(elapsed(start), 3))
                        result = attempt.finish()
                        assert publisher.publish(result)
                        writer.record_output(result)
                    start = time.perf_counter_ns()
                    writer.finish(writer.manifest_snapshot('all'), clean=True)
                    finish = elapsed(start)
                finally:
                    if not writer.session.closed:
                        try:
                            writer.finish(None, clean=False)
                        except RuntimeError:
                            pass
            assert publisher.snapshot()['all_outputs_committed'] and not errors
            assert [p.rows for p in seg.closed_image_parts(folder)] == [1, 1, 1]
            return dict(trace_format=trace_format, force_receipt=force_receipt, first_append_ms=timings[0], rollover_including_receipt_ms=timings[1:],
                        final_commit_ms=round(finish, 3), committed_outputs=publisher.snapshot()['committed_output_count'])
        finally:
            stop.set()
            worker.join(5)
            assert not worker.is_alive() and not errors, errors

    def catalog_boundary() -> dict:
        folder = root/'catalog-boundary'
        folder.mkdir()
        photos = folder/'spot_images'
        part = seg._reserve_header(folder, seg._name(0))
        seg._publish(folder, photos, [part], None)
        catalog = folder/seg._CATALOG
        original = catalog.read_bytes()
        # Synthetic metadata only: no files for entries exceeding the catalog
        # budget should ever be created or published by _publish.
        parts = [seg.ImagePart(seg._name(n), part.stamp, 0, part.sha256, '', '', day) for n in range(25000)]
        try:
            seg._publish(folder, photos, parts, None)
        except RuntimeError as error:
            assert 'catalog limit' in str(error)
        else:
            raise AssertionError('oversized catalog was accepted')
        assert catalog.read_bytes() == original and seg._names(folder) == {part.name}
        return dict(rejected_part_count=len(parts), original_catalog_bytes=len(original), preserved=True)

    return dict(payload_engine=engine, segment_limit_bytes=seg.SEGMENT_BYTE_LIMIT, catalog_limit_bytes=seg._MAX_CATALOG_BYTES,
                fanout=[fanout(n) for n in (0, 16, 256, 260)],
                size_boundary=size_boundary(), evidence_boundary=[evidence_boundary(fmt, force)
                    for fmt in ('legacy-v1', 'container-v2') for force in (False, True)],
                catalog_boundary=catalog_boundary())


def main() -> None:
    assert sys.flags.isolated and sys.dont_write_bytecode and Path.cwd().resolve() == SOURCE
    lab = SOURCE/'.tmp'
    lab.mkdir(exist_ok=True)
    free_before = shutil.disk_usage(lab).free
    with tempfile.TemporaryDirectory(dir=lab, prefix='image-live-rotation-') as temporary:
        root = Path(temporary).resolve()
        assert root.parent == lab.resolve()
        with (patch.dict(os.environ, {key: str(root) for key in ('APPDATA', 'LOCALAPPDATA', 'TEMP', 'TMP')}),
              patch.object(socket.socket, 'connect', deny_network), patch.object(socket.socket, 'bind', deny_network)):
            measurements = run(root)
        files = [path for path in root.rglob('*') if path.is_file()]
        temporary_bytes = sum(path.stat().st_size for path in files)
    assert not root.exists()
    measurements['cleanup'] = dict(removed_files=len(files), removed_bytes=temporary_bytes,
                                   disk_free_before=free_before, disk_free_after=shutil.disk_usage(lab).free)
    print(json.dumps(measurements, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
