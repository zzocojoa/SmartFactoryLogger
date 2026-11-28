package tlc2.tool.liveness;

import java.lang.reflect.Constructor;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.net.URL;
import java.net.URLClassLoader;
import java.nio.channels.FileChannel;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.Random;

/** Bounded oracle/IO probe only. Success does not complete the model obligations. */
public final class IndexStorageProbe {
    private static long comparisons;

    private static void require(boolean condition, String message) {
        comparisons++;
        if (!condition) throw new AssertionError(message);
    }

    private static Object call(Object object, String name, Class<?>[] types, Object... arguments) throws Exception {
        try { return object.getClass().getMethod(name, types).invoke(object, arguments); }
        catch (InvocationTargetException error) {
            if (error.getCause() instanceof Exception) throw (Exception) error.getCause();
            throw error;
        }
    }

    private static final class Pair {
        final Object reference;
        final NodePtrTable actual;
        Pair(Class<?> oracle, int capacity) throws Exception {
            reference = oracle.getConstructor(int.class).newInstance(capacity);
            actual = new NodePtrTable(capacity);
            slots();
        }
        void put(long key, long value) throws Exception {
            call(reference, "put", new Class<?>[]{long.class, long.class}, key, value);
            actual.put(key, value);
        }
        void get(long key) throws Exception {
            long expected = (Long) call(reference, "get", new Class<?>[]{long.class}, key);
            require(expected == actual.get(key), "get mismatch");
            int location = (Integer) call(reference, "getLoc", new Class<?>[]{long.class}, key);
            require(location == actual.getLoc(key), "getLoc mismatch");
        }
        void slots() throws Exception {
            int size = (Integer) call(reference, "getSize", new Class<?>[]{});
            require(size == actual.getSize(), "capacity mismatch");
            require((Integer) call(reference, "size", new Class<?>[]{}) == actual.size(), "count mismatch");
            for (int i = 0; i < size; i++) {
                require((Long) call(reference, "getByLoc", new Class<?>[]{int.class}, i) == actual.getByLoc(i), "element slot mismatch");
                require((Long) call(reference, "getKeyByLoc", new Class<?>[]{int.class}, i) == actual.getKeyByLoc(i), "key slot mismatch");
            }
        }
        void byLoc(long key, long value, int loc) throws Exception {
            call(reference, "putByLoc", new Class<?>[]{long.class, long.class, int.class}, key, value, loc);
            actual.putByLoc(key, value, loc);
            slots();
        }
        void reset() throws Exception {
            call(reference, "resetElems", new Class<?>[]{}); actual.resetElems(); slots();
            // Do not turn the original full-table missing-key infinite probe into a passing test.
        }
    }

    private static void tableParity(Class<?> oracle) throws Exception {
        long[] keys = {0, 1, -1, Long.MIN_VALUE, Long.MAX_VALUE, 1L << 31, 1L << 32, -(1L << 32)};
        long[] values = {0, 1, Long.MIN_VALUE, Long.MAX_VALUE, -42, Long.MAX_VALUE - 7};
        for (int initial : new int[]{0, 1, 3, 7, 15, 31, 255, 513}) {
            Pair pair = new Pair(oracle, initial);
            for (int i = 0; i < keys.length; i++) {
                pair.put(keys[i], values[i % values.length]); pair.get(keys[i]); pair.slots();
            }
            Random random = new Random(0x6d12aa71L + initial);
            for (int step = 0; step < 700; step++) {
                long key = (long) random.nextInt(128) << 32; // Deliberately colliding low31 hashes.
                if (random.nextBoolean()) pair.put(key, values[random.nextInt(values.length)]);
                pair.get(key);
                if (step % 29 == 0) pair.slots();
            }
            pair.slots();
            int count = pair.actual.size();
            pair.byLoc(12345, -1, 0);
            require(pair.actual.size() == count, "putByLoc changed count");
            pair.byLoc(Long.MIN_VALUE, Long.MAX_VALUE, pair.actual.getSize() - 1);
            pair.reset();
        }
        // A lookup and a duplicate put must still grow at the ORIGINAL threshold.
        for (boolean duplicate : new boolean[]{false, true}) {
            Pair pair = new Pair(oracle, 3); pair.put(1, 1); pair.put(2, 2);
            if (duplicate) pair.put(1, 3); else pair.get(1);
            pair.slots(); require(pair.actual.getSize() == 7, "threshold growth was optimized away");
        }
        try { new NodePtrTable(-1); throw new AssertionError("negative capacity accepted"); }
        catch (NegativeArraySizeException expected) { comparisons++; }
    }

    private static void pageAndChannelParity() throws Exception {
        BoundedIndexStorage.Store partial = BoundedIndexStorage.create(513);
        for (int i : new int[]{0, 1, 510, 511, 512}) {
            require(partial.key(i) == 0 && partial.elem(i) == -1, "new page is not initialized");
            partial.key(i, Long.MIN_VALUE + i); partial.elem(i, Long.MAX_VALUE - i);
        }
        BoundedIndexStorage.flushAndClear();
        for (int i : new int[]{0, 1, 510, 511, 512}) {
            require(partial.key(i) == Long.MIN_VALUE + i && partial.elem(i) == Long.MAX_VALUE - i,
                    "partial-page writeback changed bits");
        }
        require(Files.size(partial.path) == 513L * 16, "last-page IO extended the file");
        try { partial.key(513); throw new AssertionError("out-of-bounds location accepted"); }
        catch (ArrayIndexOutOfBoundsException expected) { comparisons++; }

        int pageCount = BoundedIndexStorage.MAX_PAGES + 37;
        BoundedIndexStorage.Store large = BoundedIndexStorage.create(pageCount * BoundedIndexStorage.PAGE_SLOTS);
        for (int page = 0; page < pageCount; page++) {
            int loc = page * BoundedIndexStorage.PAGE_SLOTS;
            large.key(loc, Long.MIN_VALUE + page); large.elem(loc, page * 31L);
        }
        for (int page = 0; page < pageCount; page++) {
            int loc = page * BoundedIndexStorage.PAGE_SLOTS;
            require(large.key(loc) == Long.MIN_VALUE + page && large.elem(loc) == page * 31L,
                    "dirty eviction lost or aliased a page");
        }
        BoundedIndexStorage.flushAndClear();
        require(large.elem((pageCount - 1) * BoundedIndexStorage.PAGE_SLOTS) == (pageCount - 1) * 31L,
                "disk reload after eviction differs");
        large.retireAfterCopy();
        try { large.elem(0); throw new AssertionError("retired store readable"); }
        catch (IllegalStateException expected) { comparisons++; }
        require(!Files.exists(large.path), "retired owned file remained");
        require(partial.elem(512) == Long.MAX_VALUE - 512, "retire damaged another store");

        List<BoundedIndexStorage.Store> stores = new ArrayList<>();
        for (int n = 0; n < BoundedIndexStorage.MAX_CHANNELS + 16; n++) {
            BoundedIndexStorage.Store store = BoundedIndexStorage.create(513);
            store.elem(512, n + 99); stores.add(store);
        }
        BoundedIndexStorage.flushAndClear();
        for (int n = 0; n < stores.size(); n++) require(stores.get(n).elem(512) == n + 99,
                "channel eviction or equal page numbers aliased stores");
        for (BoundedIndexStorage.Store store : stores) store.retireAfterCopy();
        partial.retireAfterCopy();
        // DiskGraph.reset does not close the replaced table. Global budgets still apply.
        for (int n = 0; n < 300; n++) { NodePtrTable table = new NodePtrTable(7); table.put(n, n); }
    }

    private static Object graph(ClassLoader loader, Path directory, long[] initial, long[][] edges) throws Exception {
        Files.createDirectory(directory);
        Class<?> graphClass = loader.loadClass("tlc2.tool.liveness.DiskGraph");
        Class<?> statistics = loader.loadClass("tlc2.util.statistics.IBucketStatistics");
        Object dummy = loader.loadClass("tlc2.util.statistics.DummyBucketStatistics").getConstructor().newInstance();
        Constructor<?> constructor = graphClass.getConstructor(String.class, int.class, statistics);
        Object graph = constructor.newInstance(directory.toString(), 0, dummy);
        for (long state : initial) call(graph, "addInitNode", new Class<?>[]{long.class, int.class}, state, -1);
        Class<?> nodeClass = loader.loadClass("tlc2.tool.liveness.GraphNode");
        Class<?> bitsClass = loader.loadClass("tlc2.util.BitVector");
        for (long[] edge : edges) {
            Object node = nodeClass.getConstructor(long.class, int.class).newInstance(edge[0], -1);
            for (int i = 1; i < edge.length; i++) {
                Method transition = nodeClass.getMethod("addTransition", long.class, int.class, int.class,
                        int.class, bitsClass, int.class, int.class);
                transition.invoke(node, edge[i], -1, 0, 0, bitsClass.getConstructor().newInstance(), 0, 0);
            }
            call(graph, "addNode", new Class<?>[]{nodeClass}, node);
        }
        call(graph, "createCache", new Class<?>[]{});
        return graph;
    }

    private static String path(Object graph, long state) throws Exception {
        try {
            Object vector = call(graph, "getPath", new Class<?>[]{long.class, int.class}, state, -1);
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
            Object actual = graph(IndexStorageProbe.class.getClassLoader(), work.resolve("paged-" + target),
                    new long[]{1, 7}, edges);
            try { require(path(expected, target).equals(path(actual, target)), "DiskGraph path changed"); }
            finally {
                call(expected, "close", new Class<?>[]{}); call(actual, "close", new Class<?>[]{});
            }
        }
        long[][] chain = new long[260][];
        for (int i = 0; i < chain.length; i++) chain[i] = new long[]{i + 1, i + 2};
        Object expected = graph(oracle, work.resolve("stock-chain"), new long[]{1}, chain);
        Object actual = graph(IndexStorageProbe.class.getClassLoader(), work.resolve("paged-chain"), new long[]{1}, chain);
        try { require(path(expected, 260).equals(path(actual, 260)), "grown path locations changed"); }
        finally { call(expected, "close", new Class<?>[]{}); call(actual, "close", new Class<?>[]{}); }
    }

    private static void vectors() {
        for (int loc : new int[]{0, 1, 511, 512, 513, 134217727, 134217728, 2147483646, 2147483647}) {
            for (int field = 0; field < 2; field++) {
                System.out.println("GEOMETRY_VECTOR=" + loc + "," + field + ","
                        + BoundedIndexStorage.pageOf(loc) + "," + BoundedIndexStorage.byteInPage(loc, field));
            }
        }
        for (long value : new long[]{Long.MIN_VALUE, -42, -1, 0, 1, Long.MAX_VALUE}) {
            require(BoundedIndexStorage.decode(BoundedIndexStorage.encode(value)) == value, "codec mismatch");
            System.out.println("CODEC_VECTOR=" + value + "," + BoundedIndexStorage.encode(value));
        }
    }

    public static void main(String[] args) throws Exception {
        if (args.length != 3) throw new IllegalArgumentException("mode, original jar, fresh work required");
        Path work = Path.of(args[2]).toAbsolutePath();
        if (args[0].equals("oom")) {
            byte[] cannotFit = new byte[128 * 1024 * 1024];
            System.out.println("UNEXPECTED_OOM_RETURN=" + cannotFit.length);
            throw new AssertionError("Explicit OOM injection returned");
        }
        if (args[0].equals("io-failure")) {
            BoundedIndexStorage.Store store = BoundedIndexStorage.create(513);
            store.elem(512, 42);
            try (FileChannel damaged = FileChannel.open(store.path, StandardOpenOption.WRITE)) { damaged.truncate(1); }
            BoundedIndexStorage.flushAndClear();
            throw new AssertionError("IO failure was ignored");
        }
        if (!args[0].equals("parity")) throw new IllegalArgumentException("Unknown fixed mode");
        try (URLClassLoader oracle = new URLClassLoader(new URL[]{Path.of(args[1]).toUri().toURL()},
                ClassLoader.getPlatformClassLoader())) {
            Class<?> original = oracle.loadClass("tlc2.tool.liveness.NodePtrTable");
            require(original != NodePtrTable.class, "Oracle accidentally loaded overlay");
            System.out.println("ORACLE_ORIGIN=" + original.getProtectionDomain().getCodeSource().getLocation());
            System.out.println("OVERLAY_ORIGIN=" + NodePtrTable.class.getProtectionDomain().getCodeSource().getLocation());
            tableParity(original);
            pageAndChannelParity();
            graphParity(oracle, work);
            vectors();
        }
        System.out.println("INDEX_STATS=" + BoundedIndexStorage.diagnostics());
        BoundedIndexStorage.flushAndClear();
        System.out.println("INDEX_FINAL_STATS=" + BoundedIndexStorage.diagnostics());
        System.out.println("INDEX_ASSERTIONS=" + comparisons);
        System.out.println("INDEX_UNIT_PARITY_COMPLETE_NOT_MODEL_PASS");
    }
}
