package tlc2.tool.liveness;

import java.lang.ref.ReferenceQueue;
import java.lang.ref.WeakReference;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.WeakHashMap;

/** Experimental, pinned-TLC-only array alias adapter; not a general int[] proxy. */
final class TableauRecordStorage {
    private static final int CHUNK_SLOTS = 1 << 18; // 4MiB disk chunks, not resident buffers.
    private static final int CHUNK_INTS = CHUNK_SLOTS * 4;
    private static final int CACHE_ARRAYS = 4096;
    private static final long CACHE_BYTES = 1024 * 1024;
    private static final int MAX_ALIASES = 262144;
    private static final Object LOCK = new Object();
    private static final ReferenceQueue<int[]> DEAD = new ReferenceQueue<>();
    private static final Map<Key, Alias> ALIASES = new HashMap<>();
    // Arrays use identity equals/hashCode. Values never retain the array itself.
    private static final WeakHashMap<int[], Key> IDENTITIES = new WeakHashMap<>();
    private static final LinkedHashMap<Key, int[]> HOT = new LinkedHashMap<>(16, 0.75f, true);
    private static long hotBytes;
    private static int peakAliases;
    private static long nextArena;
    private static long reads;
    private static long writes;
    private static long pressureCollections;

    private TableauRecordStorage() { }

    private record Key(Arena arena, long offset) { }
    private static final class Alias extends WeakReference<int[]> {
        final Key key;
        Alias(int[] array, Key key) { super(array, DEAD); this.key = key; }
    }

    private static void reap() {
        for (Alias alias; (alias = (Alias) DEAD.poll()) != null;) {
            ALIASES.remove(alias.key, alias);
        }
        IDENTITIES.size(); // Expunge its independently queued weak keys.
    }

    private static void register(Key key, int[] array) {
        reap();
        if (ALIASES.size() >= MAX_ALIASES) {
            pressureCollections++;
            System.gc(); // Only at the explicit metadata ceiling; never discard live aliases.
            reap();
            // Reference enqueueing may lag clearing. Drop only demonstrably cleared references.
            ALIASES.entrySet().removeIf(entry -> entry.getValue().get() == null);
            if (ALIASES.size() >= MAX_ALIASES) {
                fatal("live array alias ceiling exceeded");
            }
        }
        ALIASES.put(key, new Alias(array, key));
        IDENTITIES.put(array, key);
        peakAliases = Math.max(peakAliases, ALIASES.size());
        touch(key, array);
    }

    private static void touch(Key key, int[] array) {
        int[] previous = HOT.get(key);
        if (previous == array) return;
        previous = HOT.remove(key);
        if (previous != null) hotBytes -= bytes(previous);
        long bytes = bytes(array);
        if (bytes > CACHE_BYTES) return;
        while (!HOT.isEmpty() && (HOT.size() >= CACHE_ARRAYS || hotBytes + bytes > CACHE_BYTES)) {
            var iterator = HOT.entrySet().iterator();
            var oldest = iterator.next();
            hotBytes -= bytes(oldest.getValue());
            iterator.remove();
        }
        HOT.put(key, array); hotBytes += bytes;
    }

    private static long bytes(int[] array) { return 16L + 4L * array.length; }

    /** Called after EVERY mutation in the pinned implementation/callers. */
    static void persist(int[] array) {
        synchronized (LOCK) {
            Key key = IDENTITIES.get(array);
            // Public static helpers also accept arrays which have never belonged to a table.
            if (key != null) key.arena.write(key.offset, array);
        }
    }

    static final class Arena {
        final long id;
        final ArrayList<BoundedIndexStorage.Store> chunks = new ArrayList<>();
        int position = CHUNK_INTS;

        Arena() { synchronized (LOCK) { id = Math.incrementExact(nextArena); nextArena = id; } }

        private long append(int[] array) {
            if (array.length < 2 || array.length >= CHUNK_INTS) fatal("record length outside diagnostic bound");
            if ((long) position + 1 + array.length > CHUNK_INTS) {
                chunks.add(BoundedIndexStorage.create(CHUNK_SLOTS)); position = 0;
            }
            long offset = (long) (chunks.size() - 1) * CHUNK_INTS + position;
            position += 1 + array.length;
            integer(offset, array.length);
            write(offset, array);
            return offset;
        }

        private void write(long offset, int[] array) {
            if (integer(offset) != array.length) fatal("record alias length changed");
            for (int i = 0; i < array.length; i++) integer(offset + 1 + i, array[i]);
            writes++;
        }

        private int integer(long offset) {
            var chunk = chunks.get(Math.toIntExact(offset / CHUNK_INTS));
            int within = (int) (offset % CHUNK_INTS);
            long word = within % 4 < 2 ? chunk.key(within / 4) : chunk.elem(within / 4);
            return within % 2 == 0 ? (int) (word >>> 32) : (int) word;
        }

        private void integer(long offset, int value) {
            var chunk = chunks.get(Math.toIntExact(offset / CHUNK_INTS));
            int within = (int) (offset % CHUNK_INTS);
            long old = within % 4 < 2 ? chunk.key(within / 4) : chunk.elem(within / 4);
            long word = within % 2 == 0 ? ((long) value << 32) | (old & 0xffffffffL)
                : (old & 0xffffffff00000000L) | (value & 0xffffffffL);
            if (within % 4 < 2) chunk.key(within / 4, word); else chunk.elem(within / 4, word);
        }

        int[] get(long offset) {
            synchronized (LOCK) {
                reap();
                Key key = new Key(this, offset);
                Alias alias = ALIASES.get(key);
                int[] array = alias == null ? null : alias.get();
                if (array != null) { touch(key, array); return array; }
                int length = integer(offset);
                if (length < 2 || length >= CHUNK_INTS) fatal("stored record length invalid");
                array = new int[length];
                for (int i = 0; i < length; i++) array[i] = integer(offset + 1 + i);
                reads++;
                register(key, array); return array;
            }
        }

        long store(int[] array) {
            synchronized (LOCK) {
                Key known = IDENTITIES.get(array);
                if (known != null && known.arena != this) fatal("array belongs to another arena");
                if (known != null && known.arena == this) {
                    write(known.offset, array); return known.offset;
                }
                long offset = append(array);
                register(new Key(this, offset), array); return offset;
            }
        }

        long keyForLookup(long offset, long storedKey) {
            return liveKey(offset, storedKey, false);
        }

        /** Same-arena rehash keeps offsets. Never reconstruct a cold array. */
        long flushLiveForRelocation(long offset, long storedKey) {
            return liveKey(offset, storedKey, true);
        }

        private long liveKey(long offset, long storedKey, boolean flushLive) {
            synchronized (LOCK) {
                long end = chunks.isEmpty() ? 0 : (long) (chunks.size() - 1) * CHUNK_INTS + position;
                if (offset < 0 || offset >= end) fatal("relocation offset outside arena");
                reap();
                Alias alias = ALIASES.get(new Key(this, offset));
                int[] array = alias == null ? null : alias.get();
                if (array == null) return storedKey;
                // Preserve the old grow's writeback of an already-live array.
                // Pinned mutators persist every change; arbitrary key writes
                // remain outside the supported int[] adapter contract.
                if (flushLive) write(offset, array);
                return ((long) array[0] << 32) | (array[1] & 0xffffffffL);
            }
        }
    }

    static void clearHotForProbe() {
        synchronized (LOCK) { HOT.clear(); hotBytes = 0; }
    }

    static String diagnostics() {
        synchronized (LOCK) {
            reap();
            return "{\"scope\":\"PINNED_TABLEAU_RECORD_ADAPTER_ONLY\",\"live_aliases\":" + ALIASES.size()
                + ",\"peak_aliases\":" + peakAliases + ",\"alias_limit\":" + MAX_ALIASES
                + ",\"hot_arrays\":" + HOT.size() + ",\"hot_accounted_bytes\":" + hotBytes
                + ",\"reads\":" + reads + ",\"writes\":" + writes
                + ",\"pressure_collections\":" + pressureCollections + "}";
        }
    }

    private static void fatal(String message) {
        System.err.println("SFL_TABLEAU_STORAGE_FATAL: " + message); System.err.flush();
        Runtime.getRuntime().halt(78);
        throw new AssertionError("halt returned");
    }
}
