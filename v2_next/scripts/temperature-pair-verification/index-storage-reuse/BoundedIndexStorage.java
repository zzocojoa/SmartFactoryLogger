package tlc2.tool.liveness;

import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.channels.FileChannel;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.util.Iterator;
import java.util.LinkedHashMap;
import java.util.Map;

/** Experimental verifier-only storage. Never overwrites the original TLC JAR. */
public final class BoundedIndexStorage {
    static final int PAGE_BYTES = 8192;
    static final int SLOT_BYTES = 16;
    static final int PAGE_SLOTS = PAGE_BYTES / SLOT_BYTES;
    static final int MAX_PAGES = 32768; // 256MiB payload across ALL tables and rehashes.
    static final int MAX_CHANNELS = 32; // Includes the channel initializing a new store.
    static final String ROOT_PROPERTY = "sfl.index.storageRoot";
    private static final Shared CACHE = new Shared();

    private BoundedIndexStorage() { }

    static long pageOf(int loc) { return loc / PAGE_SLOTS; }
    static int byteInPage(int loc, int field) { return (loc % PAGE_SLOTS) * SLOT_BYTES + field * Long.BYTES; }
    static long fileBytes(int slots) { return (long) slots * SLOT_BYTES; }
    static long encode(long value) { return ~value; }
    static long decode(long value) { return ~value; }

    static Store create(int slots) {
        if (slots < 0) throw new NegativeArraySizeException(Integer.toString(slots));
        return CACHE.create(slots);
    }

    /** Metadata only; this does not grant any model-checking verdict. */
    public static String diagnostics() { return CACHE.diagnostics(); }

    static void flushAndClear() { CACHE.flushAndClear(); }

    static final class Store {
        final long id;
        final int slots;
        final long bytes;
        final Path path;
        boolean retired;

        Store(long id, int slots, Path root) {
            this.id = id;
            this.slots = slots;
            this.bytes = fileBytes(slots);
            this.path = root.resolve("index-" + id + ".bin");
        }

        private void check(int loc) {
            if (retired) throw new IllegalStateException("Retired verifier index");
            if (loc < 0 || loc >= slots) throw new ArrayIndexOutOfBoundsException(loc);
        }

        long key(int loc) { check(loc); return CACHE.word(this, loc, 0, false, 0); }
        long elem(int loc) { check(loc); return decode(CACHE.word(this, loc, 1, false, 0)); }
        void key(int loc, long value) { check(loc); CACHE.word(this, loc, 0, true, value); }
        void elem(int loc, long value) { check(loc); CACHE.word(this, loc, 1, true, encode(value)); }
        void retireAfterCopy() { CACHE.retire(this); }
    }

    private static final class Key {
        long store;
        long page;
        Key(long store, long page) { this.store = store; this.page = page; }
        @Override public int hashCode() { return Long.hashCode(store * 31 + page); }
        @Override public boolean equals(Object other) {
            return other instanceof Key && ((Key) other).store == store && ((Key) other).page == page;
        }
    }

    private static final class Page {
        final Store store;
        final long number;
        final ByteBuffer bytes;
        boolean dirty;
        Page(Store store, long number, ByteBuffer reusable) {
            this.store = store;
            this.number = number;
            this.bytes = reusable == null ? ByteBuffer.allocate(PAGE_BYTES) : reusable;
            this.bytes.clear(); // A reused partial page must not retain its previous limit.
        }
        int length() { return (int) Math.min(PAGE_BYTES, store.bytes - number * PAGE_BYTES); }
    }

    /** One lock serializes cache ownership and all IO; NodePtrTable's caller contract is unchanged. */
    private static final class Shared {
        final Path root;
        final LinkedHashMap<Key, Page> pages = new LinkedHashMap<>(16, 0.75f, true);
        final LinkedHashMap<Store, FileChannel> channels = new LinkedHashMap<>(8, 0.75f, true);
        final Key lookup = new Key(0, 0); // Never inserted: cache hits allocate no lookup objects.
        final ByteBuffer zero = ByteBuffer.allocate(1024 * 1024); // Separate 1MiB initialization scratch.
        long nextId;
        long pageReads;
        long pageWrites;
        int peakPages;
        int peakChannels;

        Shared() {
            String configured = System.getProperty(ROOT_PROPERTY);
            if (configured == null) throw new IllegalStateException("Explicit run-local index root required");
            Path candidate = Path.of(configured);
            if (!candidate.isAbsolute() || Files.isSymbolicLink(candidate)
                || !Files.isDirectory(candidate, LinkOption.NOFOLLOW_LINKS)) {
                throw new IllegalStateException("Existing absolute index directory required");
            }
            try { root = candidate.toRealPath(); }
            catch (IOException error) { throw new ExceptionInInitializerError(error); }
        }

        private void roomForChannel() throws IOException {
            if (channels.size() == MAX_CHANNELS) {
                Iterator<Map.Entry<Store, FileChannel>> iterator = channels.entrySet().iterator();
                Map.Entry<Store, FileChannel> oldest = iterator.next();
                oldest.getValue().close();
                iterator.remove();
            }
        }

        synchronized Store create(int slots) {
            Store store = new Store(Math.incrementExact(nextId), slots, root);
            nextId = store.id;
            try {
                roomForChannel();
                FileChannel channel = FileChannel.open(store.path, StandardOpenOption.CREATE_NEW,
                    StandardOpenOption.READ, StandardOpenOption.WRITE, LinkOption.NOFOLLOW_LINKS);
                channels.put(store, channel);
                peakChannels = Math.max(peakChannels, channels.size());
                // Java does not specify gap contents after extending a file. Write every zero explicitly.
                for (long offset = 0; offset < store.bytes;) {
                    zero.clear(); zero.limit((int) Math.min(zero.capacity(), store.bytes - offset));
                    int wanted = zero.remaining();
                    writeComplete(channel, zero, offset);
                    offset += wanted;
                }
                if (channel.size() != store.bytes) throw new IOException("Index initialization size differs");
                return store;
            } catch (IOException error) { throw fatal(error); }
        }

        private FileChannel channel(Store store) throws IOException {
            FileChannel channel = channels.get(store);
            if (channel == null) {
                roomForChannel();
                channel = FileChannel.open(store.path, StandardOpenOption.READ, StandardOpenOption.WRITE,
                    LinkOption.NOFOLLOW_LINKS);
                channels.put(store, channel);
                peakChannels = Math.max(peakChannels, channels.size());
            }
            if (channel.size() != store.bytes) throw new IOException("Index file size changed");
            return channel;
        }

        private static void writeComplete(FileChannel channel, ByteBuffer buffer, long offset) throws IOException {
            while (buffer.hasRemaining()) {
                int written = channel.write(buffer, offset);
                if (written <= 0) throw new IOException("Index write made no progress");
                offset += written;
            }
        }

        private void flush(Page page) throws IOException {
            if (page.dirty) {
                page.bytes.clear(); page.bytes.limit(page.length());
                writeComplete(channel(page.store), page.bytes, page.number * PAGE_BYTES);
                pageWrites++;
                page.dirty = false;
            }
        }

        private Page page(Store store, long number) throws IOException {
            lookup.store = store.id; lookup.page = number;
            Page existing = pages.get(lookup);
            if (existing != null) return existing;
            ByteBuffer reusable = null;
            if (pages.size() == MAX_PAGES) {
                Iterator<Map.Entry<Key, Page>> iterator = pages.entrySet().iterator();
                Page oldest = iterator.next().getValue();
                flush(oldest); // Successful complete write BEFORE losing the only dirty copy.
                iterator.remove();
                // The removed Page never escapes Shared; its successfully flushed buffer
                // can change owner while this same monitor still excludes every caller.
                reusable = oldest.bytes;
            }
            Page loaded = new Page(store, number, reusable); // At capacity, transfer the existing payload.
            loaded.bytes.limit(loaded.length());
            FileChannel channel = channel(store);
            long offset = number * PAGE_BYTES;
            while (loaded.bytes.hasRemaining()) {
                int count = channel.read(loaded.bytes, offset);
                if (count <= 0) throw new IOException("Short or stalled verifier index read");
                offset += count;
            }
            pageReads++;
            pages.put(new Key(store.id, number), loaded);
            peakPages = Math.max(peakPages, pages.size());
            return loaded;
        }

        synchronized long word(Store store, int loc, int field, boolean write, long value) {
            try {
                Page page = page(store, pageOf(loc));
                int offset = byteInPage(loc, field);
                if (write) { page.bytes.putLong(offset, value); page.dirty = true; return value; }
                return page.bytes.getLong(offset);
            } catch (IOException error) { throw fatal(error); }
        }

        synchronized void retire(Store store) {
            if (store.retired) throw new IllegalStateException("Index retired twice");
            try {
                // Called only AFTER the complete rehash copied this store into the new logical table.
                pages.entrySet().removeIf(entry -> entry.getValue().store == store);
                FileChannel channel = channels.remove(store);
                if (channel != null) channel.close();
                Files.delete(store.path);
                store.retired = true;
            } catch (IOException error) { throw fatal(error); }
        }

        synchronized void flushAndClear() {
            try {
                for (Page page : pages.values()) flush(page);
                pages.clear();
                for (FileChannel channel : channels.values()) channel.close();
                channels.clear();
            } catch (IOException error) { throw fatal(error); }
        }

        synchronized String diagnostics() {
            return "{\"scope\":\"EXPERIMENTAL_EXACT_INDEX_ONLY\",\"page_bytes\":" + PAGE_BYTES
                + ",\"cache_payload_limit_bytes\":" + ((long) MAX_PAGES * PAGE_BYTES)
                + ",\"cached_pages\":" + pages.size() + ",\"peak_pages\":" + peakPages
                + ",\"cached_channels\":" + channels.size() + ",\"peak_channels\":" + peakChannels
                + ",\"channel_limit\":" + MAX_CHANNELS + ",\"created_stores\":" + nextId
                + ",\"page_reads\":" + pageReads + ",\"page_writes\":" + pageWrites + "}";
        }
    }

    private static Error fatal(IOException error) {
        // TLC must not catch an IO error and accidentally continue to a success verdict.
        System.err.println("SFL_INDEX_STORAGE_FATAL: " + error);
        System.err.flush();
        Runtime.getRuntime().halt(74);
        return new AssertionError("Index IO halt unexpectedly returned", error);
    }
}
