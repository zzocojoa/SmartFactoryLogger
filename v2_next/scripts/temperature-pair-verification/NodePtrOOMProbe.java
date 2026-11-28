import tlc2.tool.liveness.NodePtrTable;

/** Exercises the original jar through its public API; does not patch TLC. */
public final class NodePtrOOMProbe {
    private static volatile byte[] retainedPadding;
    private static final long KEY_BASE = 0x100000000L;
    private static final long VALUE_BASE = 1000000L;

    public static void main(String[] args) {
        int capacity = Integer.parseInt(args[0]);
        int paddingMiB = Integer.parseInt(args[1]);
        if (capacity != 800000 || paddingMiB < 0 || paddingMiB > 30) {
            throw new IllegalArgumentException("Fixed diagnostic bounds required");
        }
        NodePtrTable table = new NodePtrTable(capacity);
        int threshold = (int)(capacity * 0.75);
        for (int i = 0; i < threshold; i++) {
            table.put(KEY_BASE + i, VALUE_BASE + i);
        }
        System.out.println("PREPARED count=" + table.size() + " capacity=" + table.getSize());
        retainedPadding = new byte[paddingMiB * 1024 * 1024];
        // Keep the padding observably live across all collections.
        if (retainedPadding.length > 0) {
            retainedPadding[retainedPadding.length - 1] = 1;
        }
        System.out.println("BEFORE_PUBLIC_GROW paddingMiB=" + paddingMiB);
        table.put(KEY_BASE + threshold, VALUE_BASE + threshold);
        int returnedCount = table.size();
        int returnedCapacity = table.getSize();
        int missingOrWrong = 0;
        int firstBadIndex = -1;
        long firstBadActual = -1;
        for (int i = 0; i <= threshold; i++) {
            long actual = table.get(KEY_BASE + i);
            if (actual != VALUE_BASE + i) {
                missingOrWrong++;
                if (firstBadIndex == -1) {
                    firstBadIndex = i;
                    firstBadActual = actual;
                }
            }
        }
        boolean preserved = missingOrWrong == 0 && returnedCount == threshold + 1;
        System.out.println("RESULT={\"capacity\":" + capacity
            + ",\"padding_mib\":" + paddingMiB
            + ",\"expected_count\":" + (threshold + 1)
            + ",\"returned_count\":" + returnedCount
            + ",\"returned_capacity\":" + returnedCapacity
            + ",\"missing_or_wrong\":" + missingOrWrong
            + ",\"first_bad_index\":" + firstBadIndex
            + ",\"first_bad_actual\":" + firstBadActual
            + ",\"preserved\":" + preserved
            + ",\"padding_still_live\":" + retainedPadding.length + "}");
        System.exit(preserved ? 0 : 23);
    }
}
