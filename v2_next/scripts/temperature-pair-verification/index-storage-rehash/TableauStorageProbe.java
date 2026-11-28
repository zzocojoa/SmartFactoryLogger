package tlc2.tool.liveness;

import java.lang.ref.WeakReference;
import java.lang.reflect.InvocationTargetException;
import java.net.URL;
import java.net.URLClassLoader;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Random;

/** Explicit pinned-binary differential fixtures; never a full-model verdict. */
public final class TableauStorageProbe {
    private static long checks;
    private static void require(boolean okay, String detail) {
        checks++; if (!okay) throw new AssertionError(detail);
    }
    private static Object call(Object target, String name, Class<?>[] types, Object... values) throws Exception {
        try { return target.getClass().getMethod(name, types).invoke(target, values); }
        catch (InvocationTargetException error) {
            if (error.getCause() instanceof Exception) throw (Exception) error.getCause();
            throw error;
        }
    }
    private static void compare(Object expected, TableauNodePtrTable actual) throws Exception {
        require((Integer) call(expected, "size", new Class<?>[]{}) == actual.size(), "count");
        int size = (Integer) call(expected, "getSize", new Class<?>[]{});
        require(size == actual.getSize(), "capacity");
        for (int slot = 0; slot < size; slot++)
            require(Arrays.equals((int[]) call(expected, "getNodesByLoc", new Class<?>[]{int.class}, slot),
                    actual.getNodesByLoc(slot)), "slot array " + slot);
    }
    private static void table(Class<?> oracle) throws Exception {
        for (int initial : new int[]{0, 1, 3, 7, 255}) {
            Object expected = oracle.getConstructor(int.class).newInstance(initial);
            TableauNodePtrTable actual = new TableauNodePtrTable(initial);
            Random random = new Random(0x39175aL + initial);
            for (int step = 0; step < 1800; step++) {
                long key = (long) random.nextInt(97) << 32;
                int tidx = random.nextInt(5), op = random.nextInt(5);
                long value = random.nextLong();
                switch (op) {
                    case 0 -> {
                        call(expected, "put", new Class<?>[]{long.class, int.class}, key, tidx);
                        actual.put(key, tidx);
                    }
                    case 1 -> {
                        call(expected, "put", new Class<?>[]{long.class, int.class, long.class}, key, tidx, value);
                        actual.put(key, tidx, value);
                    }
                    case 2 -> require((Integer) call(expected, "setDone", new Class<?>[]{long.class}, key)
                        == actual.setDone(key), "setDone location");
                    case 3 -> require((Boolean) call(expected, "isDone", new Class<?>[]{long.class}, key)
                        == actual.isDone(key), "done");
                    default -> require((Long) call(expected, "get", new Class<?>[]{long.class, int.class}, key, tidx)
                        == actual.get(key, tidx), "value");
                }
                require((Integer) call(expected, "getLoc", new Class<?>[]{long.class, int.class}, key, tidx)
                    == actual.getLoc(key, tidx), "tidx slot");
                require((Integer) call(expected, "getNodesLoc", new Class<?>[]{long.class}, key)
                    == actual.getNodesLoc(key), "key slot");
                if (step % 67 == 0) compare(expected, actual);
            }
            call(expected, "resetElems", new Class<?>[]{}); actual.resetElems(); compare(expected, actual);
        }
    }
    private static void aliases() {
        TableauNodePtrTable table = new TableauNodePtrTable(3); table.put(1, 0, 10);
        int[] held = table.getNodes(1);
        for (int i = 2; i < 6000; i++) table.put(i, 0, i);
        require(table.getNodes(1) == held, "grow/eviction lost live array identity");
        TableauNodePtrTable.putElem(held, 55, 2);
        require(table.get(1, 0) == 55, "held alias mutation after grow");
        table.put(1, 1, 60); int[] appended = table.getNodes(1);
        require(appended != held, "append retained old array");
        TableauNodePtrTable.putElem(held, 77, 2);
        require(table.get(1, 0) == 55, "detached alias overwrote appended record");
        TableauNodePtrTable.setSeen(appended, 2); TableauNodePtrTable.setParent(appended, 33);
        require(TableauNodePtrTable.isSeen(appended, 2), "seen bit");
        table.resetElems(); require(!TableauNodePtrTable.isSeen(appended, 2), "reset missed held alias");
        TableauNodePtrTable.putElem(appended, Long.MIN_VALUE + 71, 2);
        require(table.get(1, 0) == Long.MIN_VALUE + 71, "signed alias write");
        TableauNodePtrTable other = new TableauNodePtrTable(3); other.put(1, 0, 99);
        require(other.get(1, 0) == 99 && table.get(1, 0) == Long.MIN_VALUE + 71, "store isolation");
        WeakReference<int[]> weak = temporary(table);
        TableauRecordStorage.clearHotForProbe(); System.gc();
        require(weak.get() == null, "probe alias not collected");
        BoundedIndexStorage.flushAndClear();
        require(table.get(9000, 0) == 1234, "disk reload changed persisted record");
        int[] restored = table.getNodes(9000);
        require(restored == table.getNodesByLoc(table.getLoc(9000, 0)), "reloaded identity");
    }
    private static WeakReference<int[]> temporary(TableauNodePtrTable table) {
        table.put(9000, 0, 3); int[] array = table.getNodes(9000);
        TableauNodePtrTable.putElem(array, 1234, 2); return new WeakReference<>(array);
    }
    private static void change(Object table, Class<?> helpers, int kind) throws Exception {
        int[] array = (int[]) call(table, "getNodes", new Class<?>[]{long.class}, 7L);
        switch (kind) {
            case 0 -> helpers.getMethod("putElem", int[].class, long.class, int.class).invoke(null, array, -91L, 2);
            case 1 -> call(table, "putElem", new Class<?>[]{int[].class, long.class, int.class, int.class}, array, 93L, 44, 2);
            case 2 -> call(table, "setDone", new Class<?>[]{long.class}, 7L);
            case 3 -> helpers.getMethod("setSeen", int[].class).invoke(null, (Object) array);
            case 4 -> helpers.getMethod("setSeen", int[].class, int.class).invoke(null, array, 2);
            case 5 -> helpers.getMethod("setParent", int[].class, int.class).invoke(null, array, 37);
            case 6 -> {
                helpers.getMethod("setSeen", int[].class, int.class).invoke(null, array, 2);
                call(table, "resetElems", new Class<?>[]{});
            }
            default -> throw new AssertionError("unknown mutation fixture");
        }
    }
    private static WeakReference<int[]> changeActual(TableauNodePtrTable table, int kind) throws Exception {
        change(table, TableauNodePtrTable.class, kind);
        return new WeakReference<>(table.getNodes(7));
    }
    private static void persistedMutations(Class<?> oracle) throws Exception {
        Object expected = oracle.getConstructor(int.class).newInstance(8191);
        TableauNodePtrTable actual = new TableauNodePtrTable(8191);
        for (int kind = 0; kind < 7; kind++) {
            call(expected, "put", new Class<?>[]{long.class, int.class, long.class}, 7L, 3, TableauNodePtrTable.UNDONE);
            actual.put(7, 3, TableauNodePtrTable.UNDONE);
            change(expected, oracle, kind);
            int[] snapshot = ((int[]) call(expected, "getNodes", new Class<?>[]{long.class}, 7L)).clone();
            WeakReference<int[]> weak = changeActual(actual, kind);
            TableauRecordStorage.clearHotForProbe(); System.gc();
            require(weak.get() == null, "mutation alias was not collected " + kind);
            BoundedIndexStorage.flushAndClear();
            require(Arrays.equals(snapshot, actual.getNodes(7)), "disk mutation reload " + kind);
        }
    }

    private static long recordCounter(String name) {
        var match = java.util.regex.Pattern.compile("\\\"" + name + "\\\":(\\d+)")
                .matcher(TableauRecordStorage.diagnostics());
        if (!match.find()) throw new AssertionError("Missing record diagnostic: " + name);
        return Long.parseLong(match.group(1));
    }

    private static long relocationKey(int value) {
        if (value == 0) return 0;
        // Old slot is value. Keys 1..64 share new slot 16382 and wrap past
        // key zero; the remaining keys retain distinct old/new slots.
        int bucket = value <= 64 ? 16382 : value;
        long multiplier = Math.floorMod(2L * (value - bucket), 16383L);
        long low = value + multiplier * 8191;
        return ((long) (value * 0x9e3779b9) << 32) | low;
    }

    private static WeakReference<int[]> weakOnly(TableauNodePtrTable table, long key) {
        return new WeakReference<>(table.getNodes(key));
    }

    private static ArrayList<WeakReference<int[]>> mappedWeakReferences(TableauNodePtrTable table) {
        ArrayList<WeakReference<int[]>> result = new ArrayList<>();
        // By-location access does not trigger the pending public grow.
        for (int slot = 0; slot < table.getSize(); slot++) {
            int[] record = table.getNodesByLoc(slot);
            if (record != null) result.add(new WeakReference<>(record));
        }
        return result;
    }

    private static void requireOnlyTwoMappedLive(ArrayList<WeakReference<int[]>> references,
            int[] first, int[] second) {
        int live = 0;
        for (WeakReference<int[]> reference : references) {
            int[] record = reference.get();
            if (record != null) {
                require(record == first || record == second, "large grow mapped cold alias was not collected");
                live++;
            }
        }
        require(live == 2, "large grow did not retain exactly two mapped live aliases");
    }

    private static void lookupWithoutColdDecode(Class<?> oracle) throws Exception {
        Object expected = oracle.getConstructor(int.class).newInstance(8191);
        TableauNodePtrTable actual = new TableauNodePtrTable(8191);
        for (int i = 0; i < 128; i++) {
            long key = (long) (i + 1) << 32;
            call(expected, "put", new Class<?>[]{long.class, int.class, long.class}, key, 0, 1000L + i);
            actual.put(key, 0, 1000L + i);
        }
        long target = 128L << 32, missing = 999L << 32;
        int[] held = actual.getNodes(target);
        WeakReference<int[]> cold = weakOnly(actual, 1L << 32);
        TableauRecordStorage.clearHotForProbe(); System.gc();
        require(cold.get() == null, "lookup collision fixture was not cold");
        long before = recordCounter("reads"), writesBefore = recordCounter("writes");
        System.out.println("LOOKUP_COLLISION_BEGIN=HELD_TARGET_BELOW_GROW_THRESHOLD");
        require(actual.getNodesLoc(missing) == (Integer) call(expected, "getNodesLoc", new Class<?>[]{long.class}, missing), "missing collision location");
        require(actual.getNodesLoc(target) == (Integer) call(expected, "getNodesLoc", new Class<?>[]{long.class}, target), "matched collision location");
        require(actual.getNodes(missing) == null, "missing collision returned an array");
        require(actual.get(target, 0) == 1127, "matched collision value");
        require(actual.getLoc(target, 0) == (Integer) call(expected, "getLoc", new Class<?>[]{long.class, int.class}, target, 0), "matched collision tidx location");
        require(actual.getLoc(target, 1) == -1 && actual.getLoc(missing, 0) == -1, "missing collision tidx returned a location");
        long decoded = recordCounter("reads") - before;
        long written = recordCounter("writes") - writesBefore;
        compare(expected, actual);
        require(actual.getNodes(target) == held, "lookup lost held alias identity");
        System.out.println("LOOKUP_COLLISION_RECORD_READS=" + decoded);
        System.out.println("LOOKUP_COLLISION_RECORD_WRITES=" + written);
        require(decoded == 0, "LOOKUP_RECONSTRUCTED_COLLISION_RECORDS");
        require(written == 0, "LOOKUP_WROTE_RECORDS");

        long coldTarget = 2L << 32;
        WeakReference<int[]> targetWeak = weakOnly(actual, coldTarget);
        TableauRecordStorage.clearHotForProbe(); System.gc();
        require(targetWeak.get() == null, "lookup target was not cold");
        long coldReads = recordCounter("reads"), coldWrites = recordCounter("writes");
        require(actual.getNodesLoc(coldTarget) == (Integer) call(expected, "getNodesLoc", new Class<?>[]{long.class}, coldTarget), "cold key-only location");
        require(recordCounter("reads") == coldReads && recordCounter("writes") == coldWrites, "key-only lookup touched a cold record");
        require(actual.getLoc(coldTarget, 0) == (Integer) call(expected, "getLoc", new Class<?>[]{long.class, int.class}, coldTarget, 0), "cold target tidx location");
        require(actual.get(coldTarget, 0) == 1001, "cold target value");
        require(recordCounter("reads") - coldReads == 1 && recordCounter("writes") == coldWrites, "cold lookup decoded more than its target or wrote a record");
        System.out.println("LOOKUP_WITHOUT_COLD_DECODE_NOT_MODEL_PASS");
    }

    private static void mutationPathsWithoutCollisionDecode(Class<?> oracle) throws Exception {
        Object expected = oracle.getConstructor(int.class).newInstance(8191);
        TableauNodePtrTable actual = new TableauNodePtrTable(8191);
        for (int i = 0; i < 128; i++) {
            long key = (long) (i + 1) << 32;
            call(expected, "put", new Class<?>[]{long.class, int.class, long.class}, key, 0, 1000L + i);
            actual.put(key, 0, 1000L + i);
        }
        long target = 128L << 32, missing = 999L << 32;
        WeakReference<int[]> cold = weakOnly(actual, 1L << 32);
        WeakReference<int[]> targetWeak = weakOnly(actual, target);
        TableauRecordStorage.clearHotForProbe(); System.gc();
        require(cold.get() == null && targetWeak.get() == null, "mutation collision fixture was not cold");
        long readsBefore = recordCounter("reads"), writesBefore = recordCounter("writes");
        call(expected, "put", new Class<?>[]{long.class, int.class, long.class}, target, 0, TableauNodePtrTable.UNDONE);
        actual.put(target, 0, TableauNodePtrTable.UNDONE);
        require(actual.setDone(target) == (Integer) call(expected, "setDone", new Class<?>[]{long.class}, target), "collision setDone location");
        int[] detached = actual.getNodes(target);
        int[] expectedDetached = (int[]) call(expected, "getNodes", new Class<?>[]{long.class}, target);
        call(expected, "put", new Class<?>[]{long.class, int.class, long.class}, target, 1, 88L);
        actual.put(target, 1, 88L);
        int[] current = actual.getNodes(target);
        require(current != detached, "collision append kept detached identity");
        require(actual.setDone(missing) == (Integer) call(expected, "setDone", new Class<?>[]{long.class}, missing), "collision setDone insertion");
        require(actual.getLoc(target, 1) == (Integer) call(expected, "getLoc", new Class<?>[]{long.class, int.class}, target, 1), "collision appended tidx location");
        require(actual.get(target, 1) == 88 && actual.isDone(target) && actual.isDone(missing), "collision mutation result");
        require(recordCounter("reads") - readsBefore == 1, "mutation decoded unrelated collision records");
        require(recordCounter("writes") - writesBefore == 4, "mutation writeback count changed");
        TableauNodePtrTable.putElem(detached, 77, 2);
        oracle.getMethod("putElem", int[].class, long.class, int.class).invoke(null, expectedDetached, 77L, 2);
        compare(expected, actual);
        require(actual.getNodes(target) == current, "collision mutation lost current alias");
        System.out.println("MUTATION_COLLISION_PATHS_NOT_MODEL_PASS");
    }

    /** New preparation only: must cross the first large-to-large boundary. */
    private static void largeToLarge(Class<?> oracle) throws Exception {
        Object expected = oracle.getConstructor(int.class).newInstance(8191);
        TableauNodePtrTable actual = new TableauNodePtrTable(8191);
        require(relocationKey(0) == 0, "large grow zero key missing");
        require((((int) relocationKey(1) & 0x7fffffff) % 16383) == 16382
            && (((int) relocationKey(64) & 0x7fffffff) % 16383) == 16382,
            "large grow fixture lacks target collision/wrap pressure");
        for (int i = 0; i < 6142; i++) {
            long key = relocationKey(i), value = Long.MIN_VALUE + 17L * i;
            call(expected, "put", new Class<?>[]{long.class, int.class, long.class}, key, 0, value);
            actual.put(key, 0, value);
        }
        int[] zero = actual.getNodes(0);
        int[] expectedZero = (int[]) call(expected, "getNodes", new Class<?>[]{long.class}, 0L);
        long one = relocationKey(1);
        int[] detached = actual.getNodes(one);
        int[] expectedDetached = (int[]) call(expected, "getNodes", new Class<?>[]{long.class}, one);
        call(expected, "put", new Class<?>[]{long.class, int.class, long.class}, one, 1, 88L);
        actual.put(one, 1, 88L);
        int[] current = actual.getNodes(one);
        WeakReference<int[]> cold = weakOnly(actual, relocationKey(2));
        long last = relocationKey(6142), lastValue = Long.MIN_VALUE + 17L * 6142;
        call(expected, "put", new Class<?>[]{long.class, int.class, long.class}, last, 0, lastValue);
        actual.put(last, 0, lastValue);
        require(actual.getSize() == 8191 && actual.size() == 6143, "large grow fixture did not reach exact threshold");
        // Extra compatibility check: the old grow flushes a still-live array.
        // The general adapter contract continues to require audited persist helpers.
        zero[4] = 1234; expectedZero[4] = 1234;
        ArrayList<WeakReference<int[]>> mapped = mappedWeakReferences(actual);
        require(mapped.size() == 6143, "large grow mapped record count changed");
        TableauRecordStorage.clearHotForProbe(); System.gc();
        require(cold.get() == null, "large grow cold record was not collected");
        requireOnlyTwoMappedLive(mapped, zero, current);
        long readsBefore = recordCounter("reads"), writesBefore = recordCounter("writes");
        System.out.println("LARGE_REHASH_BEGIN=8191_TO_16383");
        int location = actual.getNodesLoc(0);
        long readDelta = recordCounter("reads") - readsBefore;
        long writeDelta = recordCounter("writes") - writesBefore;
        require(location == (Integer) call(expected, "getNodesLoc", new Class<?>[]{long.class}, 0L), "large grow location");
        require(actual.getSize() == 16383 && actual.size() == 6143, "large grow returned without complete capacity");
        compare(expected, actual);
        require(actual.getNodes(0) == zero && actual.getNodes(one) == current, "large grow changed a live array identity");
        require(detached != current, "large grow merged detached alias");
        TableauNodePtrTable.putElem(detached, 77, 2);
        oracle.getMethod("putElem", int[].class, long.class, int.class).invoke(null, expectedDetached, 77L, 2);
        require(actual.get(one, 0) == Long.MIN_VALUE + 17, "large grow detached alias overwrote current record");
        require(actual.get(0, 0) == Long.MIN_VALUE + 1234, "large grow lost live alias writeback");
        WeakReference<int[]> zeroWeak = new WeakReference<>(zero);
        zero = null; current = null; detached = null;
        TableauRecordStorage.clearHotForProbe(); System.gc();
        require(zeroWeak.get() == null, "large grow alias stayed strongly cached");
        BoundedIndexStorage.flushAndClear();
        compare(expected, actual);
        require(actual.get(0, 0) == Long.MIN_VALUE + 1234, "large grow live writeback was not durable after reload");
        System.out.println("LARGE_REHASH_RECORD_READS=" + readDelta);
        System.out.println("LARGE_REHASH_RECORD_WRITES=" + writeDelta);
        // Baseline is expected to fail these new efficiency assertions. They
        // are not a model verdict or a replacement for all full conditions.
        require(readDelta == 0, "LARGE_REHASH_RECONSTRUCTED_COLD_RECORDS");
        require(writeDelta == 2, "LARGE_REHASH_REWROTE_COLD_RECORDS_OR_LOST_LIVE_WRITEBACK");
        System.out.println("LARGE_REHASH_RETURNED_AND_RELOADED_NOT_MODEL_PASS");
    }
    private static Object graph(ClassLoader loader, Path directory, long[] initial, long[][] edges) throws Exception {
        Files.createDirectory(directory);
        Class<?> graphClass = loader.loadClass("tlc2.tool.liveness.TableauDiskGraph");
        Class<?> statistics = loader.loadClass("tlc2.util.statistics.IBucketStatistics");
        Object dummy = loader.loadClass("tlc2.util.statistics.DummyBucketStatistics").getConstructor().newInstance();
        java.lang.reflect.Constructor<?> constructor = graphClass.getConstructor(String.class, int.class, statistics);
        Object graph = constructor.newInstance(directory.toString(), 0, dummy);
        for (long state : initial) call(graph, "addInitNode", new Class<?>[]{long.class, int.class}, state, (int) (state % 3));
        Class<?> nodeClass = loader.loadClass("tlc2.tool.liveness.GraphNode");
        Class<?> bitsClass = loader.loadClass("tlc2.util.BitVector");
        for (long[] edge : edges) {
            Object node = nodeClass.getConstructor(long.class, int.class).newInstance(edge[0], (int) (edge[0] % 3));
            for (int i = 1; i < edge.length; i++) {
                java.lang.reflect.Method transition = nodeClass.getMethod("addTransition", long.class, int.class, int.class,
                        int.class, bitsClass, int.class, int.class);
                transition.invoke(node, edge[i], (int) (edge[i] % 3), 0, 0, bitsClass.getConstructor().newInstance(), 0, 0);
            }
            call(graph, "addNode", new Class<?>[]{nodeClass}, node);
        }
        call(graph, "createCache", new Class<?>[]{});
        return graph;
    }

    private static String path(Object graph, long state) throws Exception {
        try {
            Object vector = call(graph, "getPath", new Class<?>[]{long.class, int.class}, state, (int) (state % 3));
            int count = (Integer) call(vector, "size", new Class<?>[]{});
            long[] values = new long[count];
            for (int i = 0; i < count; i++) values[i] = (Long) call(vector, "elementAt", new Class<?>[]{int.class}, i);
            return Arrays.toString(values);
        } catch (RuntimeException expected) {
            if (expected.getMessage() == null || !expected.getMessage().startsWith("Couldn't re-create")) throw expected;
            return expected.getClass().getName() + ":" + expected.getMessage();
        }
    }

    private static void graphParity(ClassLoader oracle, Path work) throws Exception {
        long[][] edges = {{1, 2, 4, 777}, {2, 3}, {3, 2}, {4, 5}, {5}, {7, 6}, {6, 5}};
        for (long target : new long[]{1, 5, 3, 999}) {
            Object expected = graph(oracle, work.resolve("stock-" + target), new long[]{1, 7}, edges);
            Object actual = graph(TableauStorageProbe.class.getClassLoader(), work.resolve("paged-" + target),
                    new long[]{1, 7}, edges);
            try { require(path(expected, target).equals(path(actual, target)), "DiskGraph path changed"); }
            finally {
                call(expected, "close", new Class<?>[]{}); call(actual, "close", new Class<?>[]{});
            }
        }
        long[][] chain = new long[5000][];
        for (int i = 0; i < chain.length; i++) chain[i] = new long[]{i + 1, i + 2};
        Object expected = graph(oracle, work.resolve("stock-chain"), new long[]{1}, chain);
        Object actual = graph(TableauStorageProbe.class.getClassLoader(), work.resolve("paged-chain"), new long[]{1}, chain);
        try { require(path(expected, 5000).equals(path(actual, 5000)), "grown path locations changed"); }
        finally { call(expected, "close", new Class<?>[]{}); call(actual, "close", new Class<?>[]{}); }
    }

    public static void main(String[] args) throws Exception {
        Path jar = Path.of(args[1]); Files.createDirectories(Path.of(args[2]));
        try (URLClassLoader oracle = new URLClassLoader(new URL[]{jar.toUri().toURL()}, ClassLoader.getPlatformClassLoader())) {
            Class<?> original = oracle.loadClass("tlc2.tool.liveness.TableauNodePtrTable");
            if (args[0].equals("lookup-regression")) lookupWithoutColdDecode(original);
            else if (args[0].equals("rehash-regression")) largeToLarge(original);
            else if (args[0].equals("mutation-regression")) mutationPathsWithoutCollisionDecode(original);
            else {
                table(original); aliases(); persistedMutations(original);
                lookupWithoutColdDecode(original); mutationPathsWithoutCollisionDecode(original); largeToLarge(original);
                graphParity(oracle, Path.of(args[2]));
            }
        }
        System.out.println("TABLEAU_ASSERTIONS=" + checks);
        System.out.println("TABLEAU_STORAGE=" + TableauRecordStorage.diagnostics());
        System.out.println("INDEX_STORAGE=" + BoundedIndexStorage.diagnostics());
        System.out.println("TABLEAU_UNIT_PARITY_COMPLETE_NOT_MODEL_PASS");
    }
}
