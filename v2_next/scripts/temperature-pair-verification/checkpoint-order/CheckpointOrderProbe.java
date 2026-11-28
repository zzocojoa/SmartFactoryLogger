package tlc2.tool.liveness;

import java.io.DataInputStream;
import java.io.IOException;
import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.lang.reflect.Proxy;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;
import sun.misc.Unsafe;
import tlc2.tool.ConcurrentTLCTrace;
import tlc2.tool.ModelChecker;
import tlc2.tool.TLCTrace;
import tlc2.tool.fp.FPSet;
import tlc2.tool.fp.FPSetConfiguration;
import tlc2.tool.queue.IStateQueue;
import tlc2.util.BitVector;
import tlc2.util.BufferedRandomAccessFile;
import tlc2.util.statistics.DummyBucketStatistics;

/** Protocol reproducer, not a model run. Only test fixtures are written. */
public final class CheckpointOrderProbe {
    private static final List<String> EVENTS = new ArrayList<>();
    private static final CountDownLatch START = new CountDownLatch(1);
    private static final CountDownLatch PAUSED = new CountDownLatch(1);
    private static final CountDownLatch PROCEED = new CountDownLatch(1);
    private static volatile boolean resumed;
    private static volatile boolean checkpointOverlap;

    private static void need(boolean condition, String message) {
        if (!condition) throw new AssertionError(message);
    }
    private static void await(CountDownLatch latch) throws IOException {
        try { need(latch.await(10, TimeUnit.SECONDS), "barrier deadline"); }
        catch (InterruptedException e) { Thread.currentThread().interrupt(); throw new IOException(e); }
    }
    private static Field field(Class<?> cls, String name) throws ReflectiveOperationException {
        for (Class<?> c = cls; c != null; c = c.getSuperclass()) {
            try { Field f = c.getDeclaredField(name); f.setAccessible(true); return f; }
            catch (NoSuchFieldException ignored) { }
        }
        throw new NoSuchFieldException(name);
    }
    private static Unsafe unsafe() throws ReflectiveOperationException {
        Field f = Unsafe.class.getDeclaredField("theUnsafe"); f.setAccessible(true);
        return (Unsafe) f.get(null);
    }

    public static final class TraceStub extends ConcurrentTLCTrace {
        public TraceStub() throws IOException { super(null, null, null); }
        @Override public synchronized void beginChkpt() { EVENTS.add("trace.begin"); }
        @Override public void commitChkpt() { EVENTS.add("trace.commit"); }
    }
    public static final class FPStub extends FPSet {
        public FPStub() throws java.rmi.RemoteException { super(new FPSetConfiguration()); }
        @Override public FPSet init(int workers, String directory, String file) { return this; }
        @Override public long size() { return 0; }
        @Override public boolean put(long fp) { return false; }
        @Override public boolean contains(long fp) { return false; }
        @Override public long checkFPs() { return 0; }
        @Override public void beginChkpt() { EVENTS.add("fp.begin"); }
        @Override public void commitChkpt() { EVENTS.add("fp.commit"); }
        @Override public void recover(TLCTrace trace) { throw new AssertionError("unused"); }
        @Override public void recoverFP(long fp) { throw new AssertionError("unused"); }
        @Override public void beginChkpt(String name) { throw new AssertionError("unused"); }
        @Override public void commitChkpt(String name) { throw new AssertionError("unused"); }
        @Override public void recover(String name) { throw new AssertionError("unused"); }
    }
    private static final class PausedNode extends GraphNode {
        private final boolean pause;
        PausedNode(boolean pause) {
            super(1, 0); this.pause = pause;
            for (long fp = 101; fp <= 103; fp++) addTransition(fp, 0, 0, 0, null, 0, 1);
            realign();
        }
        void originalWrite(BufferedRandomAccessFile file) throws IOException { super.write(file); }
        @Override void write(BufferedRandomAccessFile file) throws IOException {
            try {
                int[] neighbors = (int[]) field(GraphNode.class, "nnodes").get(this);
                BitVector checks = (BitVector) field(GraphNode.class, "checks").get(this);
                // Same primitive sequence as pinned GraphNode.write; only the latch is added.
                file.writeNat(neighbors.length);
                for (int i = 0; i < neighbors.length; i++) {
                    file.writeInt(neighbors[i]);
                    if (pause && i == 0) { PAUSED.countDown(); await(PROCEED); }
                }
                checks.write(file);
            } catch (ReflectiveOperationException e) { throw new IOException(e); }
        }
    }
    private static String quote(String value) {
        return "\"" + value.replace("\\", "\\\\").replace("\"", "\\\"") + "\"";
    }
    public static void main(String[] args) throws Exception {
        need(args.length == 2 && (args[1].equals("live") || args[1].equals("no-live")), "fresh result folder and liveness mode required");
        boolean enabled = args[1].equals("live");
        Path root = Path.of(args[0]).toAbsolutePath();
        Files.createDirectory(root);
        Path graphFolder = Files.createDirectory(root.resolve("graph"));
        // Constructors of metadata stubs are bypassed; no RMI port or trace worker is opened.
        Unsafe allocation = unsafe();
        ModelChecker checker = (ModelChecker) allocation.allocateInstance(ModelChecker.class);
        Object trace = allocation.allocateInstance(TraceStub.class);
        Object fps = allocation.allocateInstance(FPStub.class);
        field(ModelChecker.class, "metadir").set(checker, root.toString());
        field(ModelChecker.class, "trace").set(checker, trace);
        field(ModelChecker.class, "theFPSet").set(checker, fps);
        field(ModelChecker.class, "checkLiveness").set(checker, enabled);
        PausedNode node = new PausedNode(true);
        for (String variant : List.of("original", "split")) {
            try (BufferedRandomAccessFile file = new BufferedRandomAccessFile(root.resolve(variant+".bin").toFile(), "rw")) {
                if (variant.equals("original")) node.originalWrite(file);
                else new PausedNode(false).write(file);
            }
        }
        need(Files.mismatch(root.resolve("original.bin"), root.resolve("split.bin")) == -1,
             "split writer must match original primitive serialization exactly");
        DiskGraph graph = new DiskGraph(graphFolder.toString(), 0, new DummyBucketStatistics());
        AtomicReference<Throwable> writerError = new AtomicReference<>();
        Thread writer = new Thread(() -> {
            try { await(START); synchronized (node) { graph.addNode(node); } }
            catch (Throwable e) { writerError.set(e); }
        }, "test-resumed-graph-writer");
        writer.setDaemon(true);
        IStateQueue queue = (IStateQueue) Proxy.newProxyInstance(IStateQueue.class.getClassLoader(),
                new Class<?>[]{IStateQueue.class}, (proxy, method, values) -> {
                    EVENTS.add("queue."+method.getName());
                    if (method.getName().equals("resumeAll")) { resumed = true; START.countDown(); await(PAUSED); }
                    return null;
                });
        ILiveCheck live = (ILiveCheck) Proxy.newProxyInstance(ILiveCheck.class.getClassLoader(),
                new Class<?>[]{ILiveCheck.class}, (proxy, method, values) -> {
                    EVENTS.add("live."+method.getName());
                    if (method.getName().equals("beginChkpt")) {
                        checkpointOverlap = resumed && PAUSED.getCount() == 0;
                        graph.beginChkpt();
                    } else if (method.getName().equals("commitChkpt")) graph.commitChkpt();
                    return null;
                });
        field(ModelChecker.class, "theStateQueue").set(checker, queue);
        field(ModelChecker.class, "liveCheck").set(checker, live);
        writer.start();
        try {
            Method checkpoint = ModelChecker.class.getDeclaredMethod("checkpoint");
            checkpoint.setAccessible(true); checkpoint.invoke(checker);
        } finally {
            START.countDown(); PROCEED.countDown(); writer.join(10000);
        }
        need(!writer.isAlive() && writerError.get() == null, "writer termination: "+writerError.get());
        graph.close();
        long nodesPosition = 0, pointersPosition = 0;
        if (enabled) try (DataInputStream input = new DataInputStream(Files.newInputStream(graphFolder.resolve("dgraph_0.chkpt")))) {
            nodesPosition = input.readLong(); pointersPosition = input.readLong();
            need(input.read() == -1, "checkpoint extent");
        }
        long completeBytes = Files.size(root.resolve("original.bin"));
        boolean partial = pointersPosition > 0 && nodesPosition < completeBytes;
        need(partial == checkpointOverlap, "checkpoint/event correspondence");
        need(enabled || EVENTS.stream().noneMatch(event -> event.startsWith("live.")), "disabled liveness invoked");
        String events = "[" + String.join(",", EVENTS.stream().map(CheckpointOrderProbe::quote).toList()) + "]";
        String body = "{\"scope\":\"DETERMINISTIC_CHECKPOINT_PROTOCOL_REPRODUCER_ONLY\","
                + "\"check_liveness\":"+enabled+",\"early_resume_overlap\":"+checkpointOverlap+",\"partial_graph_checkpoint\":"+partial
                + ",\"checkpoint_node_bytes\":"+nodesPosition+",\"checkpoint_pointer_bytes\":"+pointersPosition
                + ",\"completed_node_bytes\":"+completeBytes+",\"split_writer_byte_parity\":true,\"events\":"+events
                + ",\"model_checker_origin\":"+quote(ModelChecker.class.getProtectionDomain().getCodeSource().getLocation().toExternalForm())
                + ",\"original_R9_corruption_attribution\":\"NOT_VERIFIED\",\"full_conditions_completed\":0}";
        Files.writeString(root.resolve("result.json"), body, StandardCharsets.UTF_8,
                          StandardOpenOption.CREATE_NEW, StandardOpenOption.WRITE);
        System.out.println(body);
        System.exit(partial ? 41 : 0);
    }
}
