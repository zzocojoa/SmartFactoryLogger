package tlc2.tool.liveness;

import java.util.Arrays;

/** Native values for the separately frozen Lean alias model. */
public final class NativeAliasVectorProbe {
    public static void main(String[] args) {
        if (args.length == 1) {
            TableauRecordStorage.Arena arena = new TableauRecordStorage.Arena();
            int[] record = {0, 1, 0, 0, 0};
            switch (args[0]) {
                case "wrong-arena" -> {
                    arena.store(record); new TableauRecordStorage.Arena().store(record);
                }
                case "record-length" -> arena.store(new int[1]);
                case "alias-ceiling" -> {
                    int[][] held = new int[262145][];
                    for (int i = 0; i < held.length; i++) {
                        held[i] = new int[]{0, i, 0, 0, 0}; arena.store(held[i]);
                    }
                    System.out.println("UNEXPECTED_ALIASES_LIVE=" + held.length);
                }
                case "relocation-negative" -> {
                    arena.store(record); arena.flushLiveForRelocation(-2, 1);
                }
                case "relocation-past-end" -> {
                    arena.store(record); arena.flushLiveForRelocation(6, 1);
                }
                default -> throw new IllegalArgumentException("Unknown negative fixture");
            }
            throw new AssertionError("Negative fixture returned");
        }
        if (args.length != 0) throw new IllegalArgumentException("Fixed vectors only");
        TableauNodePtrTable table = new TableauNodePtrTable(8191);
        table.put(1, 0, 10);
        long first = table.get(1, 0);
        table.put(1, 0, 55);
        int[] detached = table.getNodes(1);
        table.put(1, 1, 60);
        long appended = table.get(1, 0);
        TableauNodePtrTable.putElem(detached, 77, 2);
        long[] vector = {first, appended, table.get(1, 0), TableauNodePtrTable.getElem(detached, 2)};
        if (!Arrays.equals(vector, new long[]{10, 55, 55, 77})) throw new AssertionError("Alias vector mismatch");
        System.out.println("ALIAS_MODEL_VECTOR=" + Arrays.toString(vector));
        System.out.println("ALIAS_OVERLAY_ORIGIN=" + TableauNodePtrTable.class.getProtectionDomain().getCodeSource().getLocation());
        IndexCacheVectorProbe.main(args);
        System.out.println("NATIVE_MODEL_VECTOR_BRIDGE_COMPLETE");
    }
}
