package tlc2.tool.liveness;

import java.lang.ref.WeakReference;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.util.Arrays;
import java.util.regex.Pattern;

/** Isolated qualification fixture. Never a full-model or RAM-minimum verdict. */
public final class LargeRehashProbe {
    private static final long START = System.nanoTime();
    private static final int PERMUTATION = 65537;
    private static long budgetSeconds;
    private static long checks;

    private static void require(boolean condition, String message) {
        checks++;
        if (!condition) throw new AssertionError(message);
    }

    private static void requireAt(boolean condition, String phase, String detail, int id) {
        checks++;
        // Millions of successful comparisons must not allocate error strings.
        if (!condition) throw new AssertionError(phase + ": " + detail + " " + id);
    }

    private static double elapsed() { return (System.nanoTime() - START) / 1e9; }

    private static void budget(String phase) {
        require(elapsed() < budgetSeconds, "FIXTURE_TIME_BUDGET_EXCEEDED: " + phase);
    }

    private static long counter(String json, String key) {
        var found = Pattern.compile("\\\"" + key + "\\\":(\\d+)").matcher(json);
        require(found.find(), "Missing diagnostic counter: " + key);
        return Long.parseLong(found.group(1));
    }

    private static int gcd(int left, int right) {
        while (right != 0) { int next = left % right; left = right; right = next; }
        return left;
    }

    private static long key(int id, int oldCapacity) {
        if (id == 0) return 0;
        // Unique old bucket=id. First 64 nonzero keys share the last new
        // bucket and wrap over key0; the other keys mix 512 bounded bands.
        int band = id <= 64 ? 2 * (id + 1)
            : (Integer.rotateLeft(id * 0x45d9f3b, 13) ^ (id >>> 4)) & 511;
        long low = id + (long) band * oldCapacity;
        if (low < 0 || low > 0x7fffffffL) throw new AssertionError("KEY_LOW_WORD_OUT_OF_BOUND");
        return ((long) (id * 0x9e3779b9) << 32) | low;
    }

    private static long value(int id) { return id == 0 ? Long.MIN_VALUE + 1234 : Long.MIN_VALUE + 17L * id; }

    private static void fillPrefix(TableauNodePtrTable table, int capacity, int threshold) {
        for (int step = 0; step < threshold - 1; step++) {
            int id = (int) ((long) step * PERMUTATION % threshold);
            table.put(key(id, capacity), 0, Long.MIN_VALUE + 17L * id);
            if ((step & 131071) == 0) {
                budget("fill");
                System.out.println("LARGE_GROW_FILL=" + step + ",elapsed_seconds=" + elapsed());
            }
        }
    }

    private static WeakReference<int[]> weakOnly(TableauNodePtrTable table, long key) {
        return new WeakReference<>(table.getNodes(key));
    }

    private static void awaitLiveAliases(long expected) throws InterruptedException {
        // ReferenceQueue enqueueing may lag behind weak-reference clearing.
        long until = System.nanoTime() + 10_000_000_000L;
        while (counter(TableauRecordStorage.diagnostics(), "live_aliases") != expected
                && System.nanoTime() < until) Thread.sleep(25);
        require(counter(TableauRecordStorage.diagnostics(), "live_aliases") == expected,
            "GC_PRECONDITION_LIVE_ALIAS_COUNT");
    }

    private static int[] expectedSlots(int capacity, int count, int target) {
        int[] ids = new int[target];
        Arrays.fill(ids, -1);
        for (int id = 0; id < count; id++) {
            // This independent in-memory fold follows ascending OLD buckets,
            // not the shuffled insertion order or the candidate directory.
            int slot = ((int) key(id, capacity) & 0x7fffffff) % target;
            while (ids[slot] != -1) slot = (slot + 1) % target;
            ids[slot] = id;
            if ((id & 131071) == 0) budget("expected-slot-fold");
        }
        return ids;
    }

    private static void insertExpected(int[] expected, int id, int capacity) {
        int slot = ((int) key(id, capacity) & 0x7fffffff) % expected.length;
        while (expected[slot] != -1) slot = (slot + 1) % expected.length;
        expected[slot] = id;
    }

    private static void validate(TableauNodePtrTable table, int[] expected, int capacity,
            int count, String phase) {
        int occupied = 0;
        for (int slot = 0; slot < expected.length; slot++) {
            int id = expected[slot];
            long expectedKey = id == -1 ? 0 : key(id, capacity);
            // Check lookup BEFORE decoding the body. A live array can supply
            // its key and otherwise hide a corrupt stored directory key.
            if (id != -1)
                requireAt(table.getNodesLoc(expectedKey) == slot, phase, "key-only physical lookup", id);
            int[] record = table.getNodesByLoc(slot);
            if (id == -1) requireAt(record == null, phase, "unexpected occupied slot", slot);
            else {
                occupied++;
                requireAt(record != null, phase, "missing record", id);
                requireAt(record.length == (id == 1 ? 8 : 5), phase, "record length", id);
                long fp = ((long) record[0] << 32) | (record[1] & 0xffffffffL);
                long stored = ((long) record[3] << 32) | (record[4] & 0xffffffffL);
                requireAt(fp == expectedKey, phase, "physical slot/key binding", id);
                requireAt(record[2] == 0 && stored == value(id), phase, "value/tidx", id);
                if (id == 1) {
                    long appended = ((long) record[6] << 32) | (record[7] & 0xffffffffL);
                    requireAt(record[5] == 1 && appended == 88, phase, "appended record", id);
                }
            }
            if ((slot & 131071) == 0) {
                budget(phase);
                System.out.println("LARGE_GROW_VALIDATION=" + phase + ",slot=" + slot
                    + ",elapsed_seconds=" + elapsed());
            }
        }
        require(occupied == count && table.size() == count, phase + ": count");
        require(table.getSize() == expected.length, phase + ": capacity");
    }

    private static long countFilesOfSize(Path root, long size) throws Exception {
        try (var paths = Files.list(root)) {
            long found = 0;
            for (Path path : paths.toList())
                if (Files.isRegularFile(path, LinkOption.NOFOLLOW_LINKS) && Files.size(path) == size) found++;
            return found;
        }
    }

    private static void snapshot(String phase) {
        System.out.println("LARGE_GROW_PHASE=" + phase + ",elapsed_seconds=" + elapsed());
        System.out.println("LARGE_GROW_INDEX=" + BoundedIndexStorage.diagnostics());
        System.out.println("LARGE_GROW_RECORD=" + TableauRecordStorage.diagnostics());
    }

    public static void main(String[] args) throws Exception {
        if (args.length != 1 || !(args[0].equals("small") || args[0].equals("full")))
            throw new IllegalArgumentException("Explicit small or full qualification mode required");
        int capacity = args[0].equals("full") ? 4194303 : 8191;
        int threshold = (int) (capacity * 0.75), target = Math.addExact(2 * capacity, 1);
        budgetSeconds = args[0].equals("full") ? 5400 : 300;
        require(gcd(PERMUTATION, threshold) == 1, "FILL_PERMUTATION_NOT_BIJECTIVE");
        Path root = Path.of(System.getProperty("sfl.index.storageRoot"));
        require(root.isAbsolute() && !Files.isSymbolicLink(root)
            && Files.isDirectory(root, LinkOption.NOFOLLOW_LINKS), "Fresh owned index directory required");
        try (var paths = Files.list(root)) { require(paths.findAny().isEmpty(), "Index directory is not empty"); }
        System.out.println("LARGE_GROW_SCOPE=QUALIFICATION_ONLY_NOT_MODEL_PASS");
        System.out.println("LARGE_GROW_MODE=" + args[0] + ",old=" + capacity + ",threshold=" + threshold + ",new=" + target);
        int last = (int) ((long) (threshold - 1) * PERMUTATION % threshold);
        for (int id : new int[]{0, 1, 2, 64, 65, last, threshold - 1, threshold}) {
            long fp = key(id, capacity);
            System.out.println("LARGE_GROW_INPUT_VECTOR=" + id + ":" + Long.toUnsignedString(fp, 16)
                + ":" + (((int) fp & 0x7fffffff) % capacity)
                + ":" + (((int) fp & 0x7fffffff) % target) + ":" + value(id));
        }
        System.out.println("LARGE_GROW_OVERLAY_ORIGIN=" + TableauNodePtrTable.class.getProtectionDomain().getCodeSource().getLocation());
        TableauNodePtrTable table = new TableauNodePtrTable(capacity);
        fillPrefix(table, capacity, threshold);
        require(table.size() == threshold - 1 && table.getSize() == capacity, "FILL_PREFIX_BOUNDARY");
        int[] zero = table.getNodes(0);
        TableauNodePtrTable.putElem(zero, value(0), 2);
        int[] detached = table.getNodes(key(1, capacity));
        table.put(key(1, capacity), 1, 88);
        int[] current = table.getNodes(key(1, capacity));
        require(detached != current, "APPEND_DID_NOT_DETACH");
        WeakReference<int[]> cold = weakOnly(table, key(2, capacity));
        table.put(key(last, capacity), 0, Long.MIN_VALUE + 17L * last);
        require(table.size() == threshold && table.getSize() == capacity, "EXACT_GROW_TRIGGER_BOUNDARY");
        TableauRecordStorage.clearHotForProbe(); System.gc();
        require(cold.get() == null, "GC_PRECONDITION_COLD_RECORD");
        // Fresh process: exactly zero/current mapped aliases plus detached.
        awaitLiveAliases(3);
        require(countFilesOfSize(root, 16L * capacity) == 1
            && countFilesOfSize(root, 16L * target) == 0, "OLD_DIRECTORY_FILE_PRECONDITION");
        snapshot("before-grow");
        long reads = counter(TableauRecordStorage.diagnostics(), "reads");
        long writes = counter(TableauRecordStorage.diagnostics(), "writes");
        long growStart = System.nanoTime();
        System.out.println("LARGE_GROW_BEGIN=" + capacity + "_TO_" + target);
        require(table.getNodesLoc(0) == 0, "ZERO_KEY_RELOCATION_LOCATION");
        double growSeconds = (System.nanoTime() - growStart) / 1e9;
        long readDelta = counter(TableauRecordStorage.diagnostics(), "reads") - reads;
        long writeDelta = counter(TableauRecordStorage.diagnostics(), "writes") - writes;
        System.out.println("LARGE_GROW_RETURNED_SECONDS=" + growSeconds);
        System.out.println("LARGE_GROW_RECORD_READS=" + readDelta);
        System.out.println("LARGE_GROW_RECORD_WRITES=" + writeDelta);
        budget("grow-return");
        require(table.size() == threshold && table.getSize() == target, "GROW_RETURNED_INCOMPLETE");
        require(table.getNodes(0) == zero && table.getNodes(key(1, capacity)) == current,
            "GROW_LOST_LIVE_IDENTITY");
        require(countFilesOfSize(root, 16L * capacity) == 0
            && countFilesOfSize(root, 16L * target) == 1, "GROW_DIRECTORY_RETIREMENT");
        require(readDelta == 0, "LARGE_GROW_RECONSTRUCTED_COLD_RECORDS");
        require(writeDelta == 2, "LARGE_GROW_REWROTE_COLD_OR_LOST_LIVE_WRITEBACK");
        TableauNodePtrTable.putElem(detached, 77, 2);
        require(table.get(key(1, capacity), 0) == value(1), "DETACHED_ALIAS_OVERWROTE_CURRENT");
        int[] expected = expectedSlots(capacity, threshold, target);
        validate(table, expected, capacity, threshold, "after-grow");
        table.put(key(threshold, capacity), 0, value(threshold));
        insertExpected(expected, threshold, capacity);
        require(table.get(key(threshold, capacity), 0) == value(threshold), "POST_GROW_INSERTION");
        WeakReference<int[]> zeroWeak = new WeakReference<>(zero), currentWeak = new WeakReference<>(current);
        zero = null; current = null; detached = null;
        TableauRecordStorage.clearHotForProbe(); System.gc();
        require(zeroWeak.get() == null && currentWeak.get() == null, "GC_PRECONDITION_RELOAD_ALIASES");
        awaitLiveAliases(0);
        BoundedIndexStorage.flushAndClear();
        snapshot("before-reload");
        validate(table, expected, capacity, threshold + 1, "after-reload");
        BoundedIndexStorage.flushAndClear();
        String index = BoundedIndexStorage.diagnostics();
        require(counter(index, "peak_pages") <= BoundedIndexStorage.MAX_PAGES && counter(index, "peak_channels") <= BoundedIndexStorage.MAX_CHANNELS,
            "SHARED_CACHE_OR_CHANNEL_CEILING");
        require(counter(index, "cached_pages") == 0 && counter(index, "cached_channels") == 0,
            "FIXTURE_FINAL_CACHE_CHANNEL_CLEANUP");
        budget("final");
        snapshot("complete");
        System.out.println("LARGE_GROW_RETURNED_FULLY_COMPARED_AND_RELOADED_NOT_MODEL_PASS=" + checks);
    }
}
