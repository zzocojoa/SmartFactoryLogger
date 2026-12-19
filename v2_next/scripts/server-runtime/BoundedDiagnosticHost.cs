using System;
using System.ComponentModel;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.IO.Pipes;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

// The diagnostic host owns every diagnostic child, including grandchildren.
// Recovery work that starts a long-lived operating application uses
// HiddenRecoveryHost instead, because its GUI must survive controller exit.
internal static class BoundedDiagnosticHost
{
    private const int LogLimit = 2 * 1024 * 1024; // Per output stream.
    private const uint KillOnJobClose = 0x00002000;
    private const uint JobMemoryLimit = 0x00000200;
    private const uint ExtendedStartupInfoPresent = 0x00080000;
    private const uint CreateNoWindow = 0x08000000;
    private const uint StartfUseStdHandles = 0x00000100;
    private const int JobObjectAccountingInformation = 1;
    private const int JobObjectExtendedLimitInformation = 9;
    private const int TimeoutExit = 124;
    private const int OutputLimitExit = 125;

    [StructLayout(LayoutKind.Sequential)]
    private struct BasicLimits
    {
        public long processTime, jobTime;
        public uint flags;
        public UIntPtr minWorkingSet, maxWorkingSet;
        public uint activeProcessLimit;
        public UIntPtr affinity;
        public uint priorityClass, schedulingClass;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct IoCounters
    {
        public ulong readOps, writeOps, otherOps, readBytes, writeBytes, otherBytes;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct ExtendedLimits
    {
        public BasicLimits basic;
        public IoCounters io;
        public UIntPtr processMemory, jobMemory, peakProcessMemory, peakJobMemory;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct Accounting
    {
        public long userTime, kernelTime, periodUserTime, periodKernelTime;
        public uint pageFaults, totalProcesses, activeProcesses, terminatedProcesses;
    }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    private struct StartupInfo
    {
        public uint cb;
        public string reserved, desktop, title;
        public uint x, y, xSize, ySize, xChars, yChars, fill, flags;
        public ushort showWindow, reserved2Size;
        public IntPtr reserved2, stdInput, stdOutput, stdError;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct StartupInfoEx
    {
        public StartupInfo startup;
        public IntPtr attributes;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct ProcessInfo
    {
        public IntPtr process, thread;
        public uint processId, threadId;
    }

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern IntPtr CreateJobObject(IntPtr attributes, string name);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool SetInformationJobObject(IntPtr job, int kind, ref ExtendedLimits value, uint size);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool QueryInformationJobObject(IntPtr job, int kind, out Accounting value, uint size, IntPtr returned);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool TerminateJobObject(IntPtr job, uint code);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool InitializeProcThreadAttributeList(IntPtr list, int count, uint flags, ref IntPtr size);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool UpdateProcThreadAttribute(IntPtr list, uint flags, IntPtr attribute, IntPtr value,
        IntPtr size, IntPtr previous, IntPtr returned);
    [DllImport("kernel32.dll")]
    private static extern void DeleteProcThreadAttributeList(IntPtr list);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern bool CreateProcess(string application, StringBuilder command, IntPtr processAttributes,
        IntPtr threadAttributes, bool inherit, uint flags, IntPtr environment, string directory,
        ref StartupInfoEx startup, out ProcessInfo process);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern uint WaitForSingleObject(IntPtr handle, uint milliseconds);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool GetExitCodeProcess(IntPtr handle, out uint exitCode);
    [DllImport("kernel32.dll")]
    private static extern bool CloseHandle(IntPtr handle);

    private static int Main(string[] args)
    {
        string root = AppDomain.CurrentDomain.BaseDirectory;
        try
        {
            using (var log = NewLog(root, "diagnostic-host.log"))
            {
                try
                {
                    int seconds, memoryMiB;
                    if (args.Length != 4 || Path.GetFileName(args[0]) != args[0] ||
                        !args[0].EndsWith(".ps1", StringComparison.OrdinalIgnoreCase) ||
                        args[0].IndexOfAny(Path.GetInvalidFileNameChars()) >= 0 || args[1].Length != 64 ||
                        !Int32.TryParse(args[2], out seconds) || seconds <= 0 ||
                        !Int32.TryParse(args[3], out memoryMiB) || memoryMiB <= 0)
                        throw new ArgumentException("Expected sibling .ps1, SHA-256, positive timeout seconds and memory MiB.");
                    string script = Path.Combine(root, args[0]);
                    if ((File.GetAttributes(script) & FileAttributes.ReparsePoint) != 0)
                        throw new IOException("Linked diagnostic script refused.");
                    using (var source = new FileStream(script, FileMode.Open, FileAccess.Read, FileShare.Read))
                    using (var sha = SHA256.Create())
                    {
                        string digest = BitConverter.ToString(sha.ComputeHash(source)).Replace("-", "");
                        if (!String.Equals(digest, args[1], StringComparison.OrdinalIgnoreCase))
                            throw new IOException("Diagnostic script SHA-256 does not match.");
                        return Run(root, script, seconds, memoryMiB, log);
                    }
                }
                catch (Exception error)
                {
                    Write(log, "host_error=" + error.GetType().Name + ": " + error.Message);
                    return 1;
                }
            }
        }
        catch { return 1; }
    }

    private static int Run(string root, string script, int seconds, int memoryMiB, StreamWriter log)
    {
        IntPtr job = CreateJobObject(IntPtr.Zero, null);
        Check(job != IntPtr.Zero);
        ProcessInfo worker = new ProcessInfo();
        try
        {
            var limits = new ExtendedLimits();
            limits.basic.flags = KillOnJobClose | JobMemoryLimit;
            limits.jobMemory = new UIntPtr(checked((ulong)memoryMiB * 1024 * 1024));
            Check(SetInformationJobObject(job, JobObjectExtendedLimitInformation, ref limits,
                (uint)Marshal.SizeOf(typeof(ExtendedLimits))));
            using (var stdin = new AnonymousPipeServerStream(PipeDirection.Out, HandleInheritability.Inheritable))
            using (var stdout = new AnonymousPipeServerStream(PipeDirection.In, HandleInheritability.Inheritable))
            using (var stderr = new AnonymousPipeServerStream(PipeDirection.In, HandleInheritability.Inheritable))
            using (var output = new FileStream(Path.Combine(root, "diagnostic-stdout.log"), FileMode.CreateNew,
                FileAccess.Write, FileShare.Read))
            using (var errors = new FileStream(Path.Combine(root, "diagnostic-stderr.log"), FileMode.CreateNew,
                FileAccess.Write, FileShare.Read))
            using (var exceeded = new ManualResetEventSlim(false))
            {
                string powershell = Path.Combine(Environment.SystemDirectory, "WindowsPowerShell", "v1.0", "powershell.exe");
                worker = StartInJob(job, powershell, script, root, stdin, stdout, stderr);
                stdin.DisposeLocalCopyOfClientHandle();
                stdout.DisposeLocalCopyOfClientHandle();
                stderr.DisposeLocalCopyOfClientHandle();
                stdin.Dispose(); // Child sees EOF rather than waiting for input.
                Write(log, "worker_started pid=" + worker.processId + " timeout_seconds=" + seconds + " job_memory_mib=" + memoryMiB);
                Task drainOut = Task.Factory.StartNew(() => Drain(stdout, output, exceeded), TaskCreationOptions.LongRunning);
                Task drainErr = Task.Factory.StartNew(() => Drain(stderr, errors, exceeded), TaskCreationOptions.LongRunning);
                var timer = Stopwatch.StartNew();
                int code = TimeoutExit;
                while (timer.Elapsed.TotalSeconds < seconds)
                {
                    if (exceeded.IsSet) { code = OutputLimitExit; break; }
                    uint wait = WaitForSingleObject(worker.process, 100);
                    if (wait == 0)
                    {
                        uint exit;
                        Check(GetExitCodeProcess(worker.process, out exit));
                        code = unchecked((int)exit);
                        break;
                    }
                    if (wait != 258) Check(false);
                }
                // Normal completion must also reap children that a script left behind.
                uint active = ActiveProcesses(job);
                if (active != 0)
                {
                    if (code == 0) code = 2;
                    Write(log, "terminating_job active=" + active + " code=" + code);
                    Check(TerminateJobObject(job, unchecked((uint)code)));
                }
                var stopping = Stopwatch.StartNew();
                while (ActiveProcesses(job) != 0 && stopping.ElapsedMilliseconds < 5000) Thread.Sleep(25);
                uint remaining = ActiveProcesses(job);
                if (!Task.WaitAll(new[] { drainOut, drainErr }, TimeSpan.FromSeconds(5)))
                {
                    Write(log, "output_drain_incomplete");
                    return 1;
                }
                if (exceeded.IsSet) code = OutputLimitExit;
                Write(log, "job_remaining=" + remaining + " exit=" + code);
                return remaining == 0 ? code : 1;
            }
        }
        finally
        {
            // The job handle is never inherited. Even if this host is killed,
            // the OS closes it and terminates all job members.
            CloseHandle(job);
            if (worker.process != IntPtr.Zero) CloseHandle(worker.process);
            if (worker.thread != IntPtr.Zero) CloseHandle(worker.thread);
        }
    }

    private static ProcessInfo StartInJob(IntPtr job, string exe, string script, string root,
        AnonymousPipeServerStream stdin, AnonymousPipeServerStream stdout, AnonymousPipeServerStream stderr)
    {
        IntPtr size = IntPtr.Zero;
        InitializeProcThreadAttributeList(IntPtr.Zero, 2, 0, ref size);
        if (size == IntPtr.Zero) Check(false);
        IntPtr list = Marshal.AllocHGlobal(size);
        IntPtr jobValue = Marshal.AllocHGlobal(IntPtr.Size);
        IntPtr handleValues = Marshal.AllocHGlobal(3 * IntPtr.Size);
        bool initialized = false;
        try
        {
            Check(InitializeProcThreadAttributeList(list, 2, 0, ref size));
            initialized = true;
            Marshal.WriteIntPtr(jobValue, job);
            // JOB_LIST assigns the worker during process creation, so there is
            // no interval in which executable code can run outside the job.
            Check(UpdateProcThreadAttribute(list, 0, new IntPtr(0x0002000D), jobValue,
                new IntPtr(IntPtr.Size), IntPtr.Zero, IntPtr.Zero));
            var handles = new[] { PipeHandle(stdin), PipeHandle(stdout), PipeHandle(stderr) };
            for (int i = 0; i < handles.Length; i++) Marshal.WriteIntPtr(handleValues, i * IntPtr.Size, handles[i]);
            Check(UpdateProcThreadAttribute(list, 0, new IntPtr(0x00020002), handleValues,
                new IntPtr(handles.Length * IntPtr.Size), IntPtr.Zero, IntPtr.Zero));
            var startup = new StartupInfoEx { attributes = list };
            startup.startup.cb = (uint)Marshal.SizeOf(typeof(StartupInfoEx));
            startup.startup.flags = StartfUseStdHandles;
            startup.startup.stdInput = handles[0];
            startup.startup.stdOutput = handles[1];
            startup.startup.stdError = handles[2];
            var command = new StringBuilder("\"" + exe + "\" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File \"" + script + "\"");
            ProcessInfo child;
            Check(CreateProcess(exe, command, IntPtr.Zero, IntPtr.Zero, true,
                ExtendedStartupInfoPresent | CreateNoWindow, IntPtr.Zero, root, ref startup, out child));
            return child;
        }
        finally
        {
            if (initialized) DeleteProcThreadAttributeList(list);
            Marshal.FreeHGlobal(handleValues);
            Marshal.FreeHGlobal(jobValue);
            Marshal.FreeHGlobal(list);
        }
    }

    private static IntPtr PipeHandle(AnonymousPipeServerStream pipe)
    {
        return new IntPtr(Int64.Parse(pipe.GetClientHandleAsString(), CultureInfo.InvariantCulture));
    }

    private static uint ActiveProcesses(IntPtr job)
    {
        Accounting accounting;
        Check(QueryInformationJobObject(job, JobObjectAccountingInformation, out accounting,
            (uint)Marshal.SizeOf(typeof(Accounting)), IntPtr.Zero));
        return accounting.activeProcesses;
    }

    private static void Drain(Stream input, Stream output, ManualResetEventSlim exceeded)
    {
        byte[] buffer = new byte[16384];
        int remaining = LogLimit;
        int read;
        while ((read = input.Read(buffer, 0, buffer.Length)) != 0)
        {
            int write = Math.Min(remaining, read);
            output.Write(buffer, 0, write);
            remaining -= write;
            if (write != read) { exceeded.Set(); return; }
        }
    }

    private static StreamWriter NewLog(string root, string name)
    {
        var writer = new StreamWriter(new FileStream(Path.Combine(root, name), FileMode.CreateNew,
            FileAccess.Write, FileShare.Read), new UTF8Encoding(false));
        writer.AutoFlush = true;
        return writer;
    }

    private static void Write(StreamWriter log, string message)
    {
        log.WriteLine(DateTimeOffset.Now.ToString("o", CultureInfo.InvariantCulture) + " " + message);
    }

    private static void Check(bool ok)
    {
        if (!ok) throw new Win32Exception(Marshal.GetLastWin32Error());
    }
}
