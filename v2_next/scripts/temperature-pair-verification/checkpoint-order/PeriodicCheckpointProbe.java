import java.util.concurrent.atomic.AtomicInteger;

import tlc2.TLC;
import tlc2.TLCGlobals;
import tlc2.tool.AbstractChecker;

/** Bounded diagnostic only: wake the existing coordinator, never checkpoint on this thread. */
public final class PeriodicCheckpointProbe {
    private static final AtomicInteger REQUESTS = new AtomicInteger();

    private static void origin(String name) throws Exception {
        Class<?> type = Class.forName(name);
        System.out.println("CHECKPOINT_PROBE_ORIGIN " + name + " "
                + type.getProtectionDomain().getCodeSource().getLocation());
    }

    public static void main(String[] args) throws Exception {
        origin("tlc2.tool.ModelChecker");
        origin("tlc2.TLCGlobals");
        origin("tlc2.tool.liveness.GraphNode");
        Runtime.getRuntime().addShutdownHook(new Thread(() ->
                System.out.println("CHECKPOINT_PROBE_REQUESTS=" + REQUESTS.get()),
                "checkpoint-probe-summary"));
        Thread requests = new Thread(() -> {
            long deadline = System.nanoTime() + 30_000_000_000L;
            while (System.nanoTime() < deadline) {
                AbstractChecker checker = TLCGlobals.mainChecker;
                if (checker != null) {
                    // The coordinator waits on this monitor. The release/reacquire
                    // also publishes forceChkpt's flag without a second coordinator.
                    synchronized (checker) {
                        TLCGlobals.forceChkpt();
                        REQUESTS.incrementAndGet();
                        checker.notifyAll();
                    }
                }
                try {
                    Thread.sleep(5);
                } catch (InterruptedException stop) {
                    Thread.currentThread().interrupt();
                    return;
                }
            }
        }, "checkpoint-probe-requester");
        requests.setDaemon(true);
        requests.start();
        TLC.main(args);
    }
}
