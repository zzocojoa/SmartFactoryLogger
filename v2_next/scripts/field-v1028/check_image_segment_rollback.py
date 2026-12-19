"""Offline near-full segment through rollover, retry, verified export and pinned legacy append."""

import csv
import hashlib
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import chdir
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import measure_image_ledger_startup as study


def capture(n):
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (32, 32), (2, 3, 4)).save(buf, format="JPEG")
    return dict(
        image_bytes=buf.getvalue(),
        captured_at=1797321600.0 + n,
        capture_id=f"spotimg_20261215T080000000000Z_{n:032x}",
        source_url="http://127.0.0.1/synthetic.jpg",
        source="upstream",
        image_age_ms=0.0,
        link_checked_at=1797321600.0 + n,
        observation_snapshot=dict(
            spot_service_instance_id="trial", spot_poll_seq=n, spot_last_poll_completed_at="2026-12-15T08:00:00Z"
        ),
    )


def exercise(folder):
    from backend.FacilityData import spot_image_fact as image, spot_image_segments as seg
    from backend.FacilityData.spot_image_linkage_fact import infer_spot_image_linkage_facts

    base = folder / image.SPOT_IMAGE_FACT_FILENAME
    photos = folder / "spot_images"
    num, _ = study.make_history(base, image.SPOT_IMAGE_FACT_COLUMNS, seg.STARTUP_SEGMENT_BYTES - 3500, False)
    # Out-of-order but unique last two rows must reach the full check.
    with base.open("r+b") as h:
        h.seek(-2048, os.SEEK_END)
        block = h.read().splitlines(keepends=True)
        h.seek(-2048, os.SEEK_END)
        h.write(b"".join([*block[:-2], block[-1], block[-2]]))
    before = base.stat().st_size
    receipt = image.SpotImageCaptureWriter(folder, photos).manifest_snapshot("live")
    assert receipt.row_count == num and before < seg.STARTUP_SEGMENT_BYTES
    start = time.perf_counter()
    with patch.object(seg, "_inspect", wraps=seg._inspect) as strict:
        seg.prepare_legacy_image_parts(folder, photos, receipt)
        assert strict.call_count == 1
    preparation = round((time.perf_counter() - start) * 1000, 3)
    opens = []
    writes = []
    scans = []
    for n in range(1, 5):
        start = time.perf_counter()
        with seg.image_segment_session(folder, photos) as run:
            opens.append(round((time.perf_counter() - start) * 1000, 3))
            assert run.writer.fact_path == base
            with patch.object(
                run.writer, "_load_known_facts_by_capture_id", wraps=run.writer._load_known_facts_by_capture_id
            ) as lookup:
                run.write_capture(**capture(n))
                scans.append(lookup.call_count)
            writes.append(round((time.perf_counter() - start) * 1000, 3))
            assert base.stat().st_size < seg.STARTUP_SEGMENT_BYTES
            if n == 4:
                while run.writer.fact_path == base:
                    n += 1
                    assert n < 20
                    run.write_capture(**capture(n))
    crossing = base.stat().st_size
    original = hashlib.sha256(base.read_bytes()).hexdigest()
    last = n
    assert crossing <= seg.STARTUP_SEGMENT_BYTES
    with seg.image_segment_session(folder, photos) as run:
        assert run.writer.fact_path != base
        run.write_capture(**capture(last))
        assert run.writer.written_count == 0
        run.write_capture(**capture(last + 1))
        assert run.writer.written_count == 1
    parts = seg.closed_image_parts(folder)
    assert [part.rows for part in parts] == [num + last - 1, 2]
    assert hashlib.sha256(base.read_bytes()).hexdigest() == original == parts[0].sha256
    rollback = folder / "legacy-rehearsal"
    rollback.mkdir()
    exported = rollback / base.name
    expected = num + last + 1
    assert seg.export_legacy_image_facts(folder, exported) == expected
    with exported.open(encoding="utf-8-sig", newline="") as f:
        tail = [row for row in csv.DictReader(f) if row["spot_service_instance_id"] == "trial"]
    assert len(tail) == last + 1 and len({r["spot_image_capture_id"] for r in tail}) == last + 1
    source = [
        dict(
            timestamp_utc="2026-12-15T08:00:00Z",
            sample_seq=str(k),
            spot_observation_key=f"trial:{k}",
            spot_image_capture_id_nearest=capture(k)["capture_id"],
        )
        for k in range(1, last + 2)
    ]
    links = infer_spot_image_linkage_facts(source, tail, source_csv_sha256="b" * 64)
    assert all(r["realtime_pointer_status"] == "same_as_posthoc" for r in links)
    for row in tail:
        rel = row["spot_image_path"]
        assert Path(rel).parts[0] == "spot_images" and ".." not in Path(rel).parts
        (rollback / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(folder / rel, rollback / rel)
    sha = hashlib.sha256(exported.read_bytes()).hexdigest()
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "-X",
            "utf8",
            str(Path(__file__).resolve()),
            "legacy",
            str(expected),
            str(last),
            sha,
        ],
        check=True,
        encoding="utf8",
        capture_output=True,
        cwd=rollback,
        timeout=60,
    )
    assert "LEGACY PASS" in result.stdout
    assert sum(p.rows for p in seg.closed_image_parts(folder)) == expected
    return dict(
        beforeBytes=before,
        crossingBytes=crossing,
        strictPreparationMs=preparation,
        nearFullOpenMs=opens,
        nearFullFirstImageMs=writes,
        redundantScans=scans,
        sealedRows=parts[0].rows,
        activeRows=parts[-1].rows,
        mergedRows=expected,
        matchedNewLinks=len(links),
        legacyAppendedRows=1,
        legacyReplayAddedRows=0,
        originalAfterSwitchIntact=True,
        legacyBuild=study.BUILD,
        sourceSha=hashlib.sha256(Path(seg.__file__).read_bytes()).hexdigest(),
    )


def complete_rehearsal(folder):
    """Every synthetic row has a JPEG and observation key, including the adopted base."""
    from backend.FacilityData import spot_image_fact as image, spot_image_segments as seg
    from backend.FacilityData.spot_image_history import closed_history
    from scripts.infer_spot_image_linkage_for_csv import infer_spot_image_linkage_from_csv
    from scripts.validate_csv_v2_shadow import validate_spot_image_fact_manifest, validate_spot_image_linkage_fact_manifest
    from scripts.validate_spot_image_files import audit_image_files

    base, photos = folder / image.SPOT_IMAGE_FACT_FILENAME, folder / "spot_images"
    old = image.SpotImageCaptureWriter(folder, photos)
    for k in (1, 2):
        old.write_capture(**capture(k))
    receipt = old.manifest_snapshot("all")
    seg.prepare_legacy_image_parts(folder, photos, receipt)
    with patch.object(seg, "STARTUP_SEGMENT_BYTES", 1):
        # Out-of-order IDs, replay in an earlier segment, and an empty last file.
        for batch in ((4, 3), (4, 5, 6), ()):
            writer = seg.QueuedImageWriter(folder, photos)
            for k in batch:
                writer.write_capture(**capture(k))
            writer.finish(writer.manifest_snapshot("all") if batch else receipt, clean=True)
            receipt = writer.receipt
    manifest = image.build_spot_image_fact_manifest(
        log_path=folder, capture_root=photos, enabled=True, mode=receipt.mode, fact_filename=receipt.fact_path.name,
        health=None, runtime_stats={"fact_manifest_state_ready": True, "fact_row_count": receipt.row_count,
                                   "fact_sha256": receipt.sha256})
    manifest.update(image_shutdown_id="synthetic-closeout", segments=writer.metadata(receipt.row_count)["segments"])
    final = folder / image.SPOT_IMAGE_FACT_FINAL_MANIFEST_FILENAME
    with seg.confirmed_catalog(receipt):
        final.write_text(json.dumps(manifest), encoding="utf8")
    history = closed_history(base)
    assert [p["rows"] for p in history.parts] == [2, 2, 2, 0]
    table = folder / "synthetic.csv"
    with table.open("x", encoding="utf-8-sig", newline="") as stream:
        rows = csv.writer(stream)
        rows.writerow(["sample_seq", "timestamp_utc", "spot_observation_key", "spot_image_capture_id_nearest"])
        for n in range(1, 7):
            rows.writerow([n, "2026-12-15T08:00:00Z", f"trial:{n}", capture(n)["capture_id"]])
    meta = table.with_suffix(".metadata.json")
    meta.write_text(json.dumps({"spot_image_fact_manifest": manifest}), encoding="utf8")
    errors, counts = validate_spot_image_fact_manifest({}, meta, base, final)
    assert not errors and counts["spot_image_fact_actual_row_count"] == "6", errors
    linked, report = infer_spot_image_linkage_from_csv(input_path=table, spot_image_fact_path=base,
        fact_output_path=folder / "joined.csv", report_output_path=folder / "joined.json")
    assert report["spot_image_fact"] == dict(file=history.catalog.name, row_count=6, sha256=history.digest)
    assert [r["image_fact_row_number"] for r in linked] == ["2", "3", "5", "4", "6", "7"]
    assert all(r["realtime_pointer_status"] == "same_as_posthoc" for r in linked)
    errors, _ = validate_spot_image_linkage_fact_manifest(json.loads(meta.read_text(encoding="utf8")), meta, table)
    assert not errors, errors
    audit = audit_image_files(base, photos, folder.parent / "before")
    assert audit["status"] == "PASS" and audit["checked_file_count"] == 6, audit
    history.confirm()
    target = folder / "legacy-rehearsal"
    target.mkdir()
    exported = target / base.name
    assert seg.export_legacy_image_facts(folder, exported) == 6
    with exported.open(encoding="utf-8-sig", newline="") as stream:
        assert list(csv.reader(stream)) == [image.SPOT_IMAGE_FACT_COLUMNS, *history.rows()]
    shutil.copytree(photos, target / photos.name)
    copied = audit_image_files(exported, target / photos.name, folder.parent / "after")
    assert copied["status"] == "PASS" and copied["checked_file_count"] == 6, copied
    restored, _ = infer_spot_image_linkage_from_csv(input_path=table, spot_image_fact_path=exported,
        metadata_path=target / "copy.metadata.json", fact_output_path=target / "joined.csv",
        report_output_path=target / "joined.json")
    assert linked == restored
    sha = hashlib.sha256(exported.read_bytes()).hexdigest()
    child = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(Path(__file__).resolve()),
                            "legacy", "6", "5", sha], cwd=target, check=True, text=True, timeout=60,
                           stdout=subprocess.PIPE)
    assert "LEGACY PASS" in child.stdout
    after = audit_image_files(exported, target / photos.name, folder.parent / "appended")
    assert after["status"] == "PASS" and after["checked_file_count"] == 7, after
    history.confirm()
    return dict(parts=[2, 2, 2, 0], jpegBefore=6, jpegRestored=6, observationLinksPreserved=6,
                legacyBuild=study.BUILD, replayAddedRows=0, jpegAfterAppend=7, syntheticOnly=True)


def legacy():
    folder = Path.cwd()
    assert (
        folder.name == "legacy-rehearsal"
        and folder.parent.parent.parent == study.LAB
        and folder.parent.parent.name.startswith("near-full-")
        and folder.parent.name in ("originalLookup", "checkedLookup")
    )
    assert os.environ.get("HOME") == str(folder.parent.parent)
    sys.path.insert(0, str(study.NATIVE))
    from backend.FacilityData import spot_image_fact as image

    assert Path(image.__file__).resolve().is_relative_to(study.NATIVE)
    count, last = int(sys.argv[2]), int(sys.argv[3])
    old = image.SpotImageCaptureWriter(folder, folder / "spot_images")
    assert old.try_manifest_stats() == (count, sys.argv[4], True)
    for n in (last, last + 1):
        old.write_capture(**capture(n))
        assert old.written_count == 0
    old.write_capture(**capture(last + 2))
    assert old.written_count == 1 and old.fact_row_count == count + 1
    reopened = image.SpotImageCaptureWriter(folder, folder / "spot_images")
    assert reopened.try_manifest_stats() == (count + 1, hashlib.sha256(old.fact_path.read_bytes()).hexdigest(), True)
    print("LEGACY PASS")


def main():
    assert sys.flags.isolated and sys.dont_write_bytecode and not sys.flags.optimize
    complete = sys.argv[1:] == ["--complete"]
    if len(sys.argv) > 1 and not complete:
        assert len(sys.argv) == 5 and sys.argv[1] == "legacy"
        with (
            patch.object(socket.socket, "connect", study.deny_network),
            patch.object(socket.socket, "bind", study.deny_network),
        ):
            legacy()
        return
    assert Path.cwd() == study.HOME and study.LAB.resolve().parent == study.HOME / ".tmp"
    assert (
        subprocess.check_output(["git", "-C", str(study.NATIVE), "rev-parse", "HEAD"], text=True).strip() == study.BUILD
    )
    assert not subprocess.check_output(["git", "-C", str(study.NATIVE), "diff", "--name-only", "HEAD", "--", "backend"])
    sys.path.insert(0, str(study.HOME))
    study.LAB.mkdir(exist_ok=True)
    output = study.LAB / (("whole-history-" if complete else "near-full-") + datetime.now().strftime("%Y%m%d-%H%M%S") + ".json")
    with (
        tempfile.TemporaryDirectory(dir=study.LAB, prefix="near-full-") as temp,
        chdir(temp),
        patch.dict(os.environ, {k: temp for k in ("APPDATA", "LOCALAPPDATA", "HOME", "USERPROFILE", "TEMP", "TMP")}),
        patch.object(socket.socket, "connect", study.deny_network),
        patch.object(socket.socket, "bind", study.deny_network),
    ):
        from backend.FacilityData import spot_image_fact as image, spot_image_segments as seg

        data = {}
        for label in (("checkedLookup",) if complete else ("originalLookup", "checkedLookup")):
            folder = Path(temp) / label
            folder.mkdir()
            if complete:
                data[label] = complete_rehearsal(folder)
            elif label == "originalLookup":
                with patch.object(
                    seg._ActiveWriter,
                    "_existing_fact_for_capture_id",
                    image.SpotImageCaptureWriter._existing_fact_for_capture_id,
                ):
                    data[label] = exercise(folder)
            else:
                data[label] = exercise(folder)
        if not complete:
            assert data["originalLookup"]["redundantScans"] == [1] * 4
            assert data["checkedLookup"]["redundantScans"] == [0] * 4
    assert not Path(temp).exists()
    with output.open("x", encoding="utf8") as file:
        json.dump(data, file, indent=2)
    print(output)
    print(json.dumps(data))


if __name__ == "__main__":
    main()
