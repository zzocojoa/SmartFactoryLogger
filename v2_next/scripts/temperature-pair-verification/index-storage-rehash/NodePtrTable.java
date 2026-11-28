// Derived from TLC revision5a47802 NodePtrTable.java.
// Copyright (c) 2003 Microsoft Corporation. All rights reserved.
// Original algorithm: https://github.com/tlaplus/tlaplus/blob/5a47802/tlatools/org.lamport.tlatools/src/tlc2/tool/liveness/NodePtrTable.java
package tlc2.tool.liveness;

/** Experimental classpath overlay: exact original slots, backed by bounded page storage. */
public class NodePtrTable {
    private int count;
    private int length;
    private int thresh;
    private BoundedIndexStorage.Store store;

    public NodePtrTable(int size) {
        count = 0;
        length = size;
        thresh = (int) (size * 0.75);
        store = BoundedIndexStorage.create(size);
    }

    public final void put(long key, long elem) {
        if (count >= thresh) grow();
        int loc = ((int) key & 0x7FFFFFFF) % length;
        while (true) {
            if (store.elem(loc) == -1) {
                store.key(loc, key); store.elem(loc, elem); count++; return;
            }
            if (store.key(loc) == key) { store.elem(loc, elem); return; }
            loc = (loc + 1) % length;
        }
    }

    public final int getLoc(long key) {
        if (count >= thresh) grow();
        int loc = ((int) key & 0x7FFFFFFF) % length;
        while (true) {
            if (store.elem(loc) == -1) return -1;
            if (store.key(loc) == key) return loc;
            loc = (loc + 1) % length;
        }
    }

    public final long get(long key) {
        if (count >= thresh) grow();
        int loc = ((int) key & 0x7FFFFFFF) % length;
        while (true) {
            if (store.elem(loc) == -1) return -1;
            if (store.key(loc) == key) return store.elem(loc);
            loc = (loc + 1) % length;
        }
    }

    public final long getByLoc(int loc) { return store.elem(loc); }
    public final long getKeyByLoc(int loc) { return store.key(loc); }
    public final void putByLoc(long key, long elem, int loc) { store.key(loc, key); store.elem(loc, elem); }

    public void resetElems() {
        // Preserve the original behavior EVEN for empty cells: -1 becomes Long.MAX_VALUE.
        for (int i = 0; i < length; i++) store.elem(i, store.elem(i) & Long.MAX_VALUE);
    }

    private void grow() {
        final int newLength = 2 * length + 1;
        // Preserve invalid-size rejection on int overflow; never silently clamp a full table.
        BoundedIndexStorage.Store next = BoundedIndexStorage.create(newLength);
        int nextCount = 0;
        for (int i = 0; i < length; i++) {
            final long elem = store.elem(i);
            if (elem != -1) {
                final long key = store.key(i);
                int loc = ((int) key & 0x7FFFFFFF) % newLength;
                while (true) {
                    if (next.elem(loc) == -1) {
                        next.key(loc, key); next.elem(loc, elem); nextCount++; break;
                    }
                    if (next.key(loc) == key) { next.elem(loc, elem); break; }
                    loc = (loc + 1) % newLength;
                }
            }
        }
        BoundedIndexStorage.Store previous = store;
        store = next; count = nextCount; length = newLength; thresh = (int) (newLength * 0.75);
        previous.retireAfterCopy();
    }

    public final int size() { return count; }
    public final int getSize() { return length; }
}
