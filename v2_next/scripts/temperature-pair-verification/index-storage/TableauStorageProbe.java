package tlc2.tool.liveness;

import java.lang.ref.WeakReference;
import java.lang.reflect.InvocationTargetException;
import java.net.URL;
import java.net.URLClassLoader;
import java.nio.file.Files;
import java.nio.file.Path;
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
            table(original); aliases(); persistedMutations(original); graphParity(oracle, Path.of(args[2]));
        }
        System.out.println("TABLEAU_ASSERTIONS=" + checks);
        System.out.println("TABLEAU_STORAGE=" + TableauRecordStorage.diagnostics());
        System.out.println("INDEX_STORAGE=" + BoundedIndexStorage.diagnostics());
        System.out.println("TABLEAU_UNIT_PARITY_COMPLETE_NOT_MODEL_PASS");
    }
}
