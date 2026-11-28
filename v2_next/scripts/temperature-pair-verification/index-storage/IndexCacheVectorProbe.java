package tlc2.tool.liveness;

/** Concrete cache-view vectors corresponding to BoundedIndexCache.lean. */
public final class IndexCacheVectorProbe {
    private static String read(BoundedIndexStorage.Store store, int slot) {
        try { return Long.toString(store.key(slot)); }
        catch (IllegalStateException retired) { return "NONE"; }
    }

    private static void emit(String name, BoundedIndexStorage.Store a, BoundedIndexStorage.Store b) {
        System.out.println("CACHE_VECTOR=" + name + "," + read(a, 0) + "," + read(b, 0) + "," + read(a, 512));
    }

    public static void main(String[] args) {
        if (args.length != 0) throw new IllegalArgumentException("Fixed cache vector fixture");
        BoundedIndexStorage.Store a = BoundedIndexStorage.create(1024);
        BoundedIndexStorage.Store b = BoundedIndexStorage.create(512);
        emit("initial", a, b);
        a.key(0, 1); b.key(0, 2);
        emit("twoDirty", a, b);
        BoundedIndexStorage.flushAndClear();
        emit("evicted", a, b);
        a.key(512, 3);
        emit("thirdWrite", a, b);
        // More distinct pages than the GLOBAL cache: old dirty pages must survive real eviction.
        BoundedIndexStorage.Store filler = BoundedIndexStorage.create(
                (BoundedIndexStorage.MAX_PAGES + 3) * BoundedIndexStorage.PAGE_SLOTS);
        for (int page = 0; page < BoundedIndexStorage.MAX_PAGES + 3; page++) {
            filler.key(page * BoundedIndexStorage.PAGE_SLOTS);
        }
        emit("evictedAll", a, b);
        a.retireAfterCopy(); // This test releases ownership; the original table rehash copies before this call.
        emit("retired", a, b);
        b.retireAfterCopy(); filler.retireAfterCopy();
        BoundedIndexStorage.flushAndClear();
        System.out.println("INDEX_FINAL_STATS=" + BoundedIndexStorage.diagnostics());
        System.out.println("CACHE_NATIVE_VECTORS_COMPLETE");
    }
}
