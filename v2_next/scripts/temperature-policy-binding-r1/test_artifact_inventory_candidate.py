"""Exercise live-file counting and transient path changes without running TLC."""
from contextlib import nullcontext
from pathlib import Path
import stat
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import artifact_inventory_scan as inventory
from prepare_policy_run import load_runner


def file_info(mode, size=0, attributes=0):
    return SimpleNamespace(st_mode=mode, st_size=size, st_file_attributes=attributes)


class Entry:
    def __init__(self, path, info):
        self.path = path
        self.name = Path(path).name
        self.info = info

    def stat(self, *, follow_symlinks):
        assert follow_symlinks is False
        return self.info


class InventoryTests(unittest.TestCase):
    root = Path(r"C:\fake\inventory")

    def scan_tree(self, entries, current_info):
        def read_stat(path, *, follow_symlinks):
            self.assertFalse(follow_symlinks)
            return current_info[Path(path)]

        def scan(path):
            return nullcontext(entries[Path(path)])

        with patch.object(inventory.os, "stat", side_effect=read_stat), patch.object(inventory.os, "scandir", side_effect=scan):
            return inventory.artifact_inventory(self.root)

    def test_sealed_observation_and_mutable_java_output(self):
        phase = self.root / "DrainTerminates"
        log = phase / "stdout-stderr.log"
        memory = phase / "owned-memory-10.json"
        directory = file_info(stat.S_IFDIR)
        entries = {self.root: [Entry(phase, directory)],
                   phase: [Entry(log, file_info(stat.S_IFREG, 2)), Entry(memory, file_info(stat.S_IFREG, 4))]}
        result = self.scan_tree(entries, {self.root: directory, phase: directory, log: file_info(stat.S_IFREG, 195)})
        self.assertEqual(result["files"], 2)
        self.assertEqual(result["bytes"], 199)
        self.assertEqual(result["bytes_by_role"], {"other": 195, "sealed_observation": 4})

    def test_nested_state_keeps_fresh_sizes_even_with_observation_name(self):
        phase = self.root / "CallerReturns"
        states = phase / "states"
        state = states / "owned-memory-10.json"
        directory = file_info(stat.S_IFDIR)
        entries = {self.root: [Entry(phase, directory)], phase: [Entry(states, directory)],
                   states: [Entry(state, file_info(stat.S_IFREG, 4))]}
        fresh = {self.root: directory, phase: directory, states: directory, state: file_info(stat.S_IFREG, 1024)}
        self.assertEqual(self.scan_tree(entries, fresh)["bytes_by_role"], {"other": 1024})

    def test_directory_replaced_by_reparse_point_is_rejected_before_traversal(self):
        directory = file_info(stat.S_IFDIR)
        phase = self.root / "DrainTerminates"
        replaced = file_info(stat.S_IFDIR, attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
        with self.assertRaisesRegex(ValueError, "reparse point"):
            self.scan_tree({self.root: [Entry(phase, directory)]}, {self.root: directory, phase: replaced})

    def test_mutable_file_replaced_by_reparse_point_is_rejected(self):
        directory = file_info(stat.S_IFDIR)
        path = self.root / "mutable.log"
        replaced = file_info(stat.S_IFREG, attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
        with self.assertRaisesRegex(ValueError, "reparse point"):
            self.scan_tree({self.root: [Entry(path, file_info(stat.S_IFREG, 1))]},
                           {self.root: directory, path: replaced})

    def test_disappearing_child_directory_is_not_counted(self):
        with patch.object(inventory.os, "stat", side_effect=[file_info(stat.S_IFDIR), FileNotFoundError]):
            with patch.object(inventory.os, "scandir", return_value=nullcontext(
                    [Entry(self.root / "old-checkpoint", file_info(stat.S_IFDIR))])):
                self.assertEqual(inventory.artifact_inventory(self.root)["bytes"], 0)

    def test_missing_root_fails(self):
        with patch.object(inventory.os, "stat", side_effect=FileNotFoundError):
            with self.assertRaises(FileNotFoundError):
                inventory.artifact_inventory(self.root)


class ExistingGuardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        contract, _ = load_runner()
        cls.native = contract.c.load_native()
        cls.policy = contract.POLICY

    def guard_case(self, free, total, log_size):
        log = SimpleNamespace(exists=lambda: True, stat=lambda: SimpleNamespace(st_size=log_size))
        with patch.object(self.native.psutil, "disk_usage", return_value=SimpleNamespace(free=free)):
            with patch.object(inventory, "artifact_inventory", return_value={"bytes": total}):
                with inventory.use_candidate_inventory(self.native):
                    self.native.storage_guard(InventoryTests.root, log)

    def test_exact_boundaries_pass_original_guard(self):
        self.guard_case(self.policy["disk_floor_bytes"], self.policy["artifact_cap_bytes"],
                        self.policy["log_cap_bytes"])

    def test_disk_floor_rejects_and_restores_original_size_lookup(self):
        original = self.native.artifact_size
        with self.assertRaisesRegex(AssertionError, "disk floor breached"):
            self.guard_case(self.policy["disk_floor_bytes"] - 1, 0, 0)
        self.assertIs(self.native.artifact_size, original)

    def test_artifact_cap_rejects_original_guard(self):
        with self.assertRaisesRegex(AssertionError, "artifact cap breached"):
            self.guard_case(self.policy["disk_floor_bytes"], self.policy["artifact_cap_bytes"] + 1, 0)

    def test_log_cap_rejects_original_guard(self):
        with self.assertRaisesRegex(AssertionError, "log cap breached"):
            self.guard_case(self.policy["disk_floor_bytes"], 0, self.policy["log_cap_bytes"] + 1)

    def test_nested_inventory_is_rejected_and_original_is_restored(self):
        original = self.native.artifact_size
        with inventory.use_candidate_inventory(self.native):
            with self.assertRaisesRegex(ValueError, "Nested artifact inventory"):
                with inventory.use_candidate_inventory(self.native):
                    self.fail("A second inventory binding was accepted")
        self.assertIs(self.native.artifact_size, original)


if __name__ == "__main__":
    unittest.main()
