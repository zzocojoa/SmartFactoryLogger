using System;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Threading.Tasks;

// Compile as a Windows GUI executable (/target:winexe), so Task Scheduler
// never creates a console for the recovery controller itself.
internal static class HiddenRecoveryHost
{
    private static int Main(string[] args)
    {
        string root = AppDomain.CurrentDomain.BaseDirectory;
        try
        {
            // Each recovery run has its own directory and immutable inputs.
            // Refuse an existing log rather than overwriting previous evidence.
            using (var log = new StreamWriter(new FileStream(
                Path.Combine(root, "hidden-recovery-host.log"), FileMode.CreateNew,
                FileAccess.Write, FileShare.Read), new UTF8Encoding(false)))
            {
                log.AutoFlush = true;
                try
                {
                    if (args.Length != 2 || Path.GetFileName(args[0]) != args[0] ||
                        !args[0].EndsWith(".ps1", StringComparison.OrdinalIgnoreCase) ||
                        args[0].IndexOfAny(Path.GetInvalidFileNameChars()) >= 0 ||
                        args[1].Length != 64)
                        throw new ArgumentException("Expected a sibling .ps1 filename and its SHA-256.");

                    string script = Path.Combine(root, args[0]);
                    if ((File.GetAttributes(script) & FileAttributes.ReparsePoint) != 0)
                        throw new IOException("Linked recovery script refused.");

                    // Keep the verified script read-locked until execution ends.
                    using (var input = new FileStream(script, FileMode.Open, FileAccess.Read, FileShare.Read))
                    using (var sha256 = SHA256.Create())
                    {
                        string digest = BitConverter.ToString(sha256.ComputeHash(input)).Replace("-", "");
                        if (!String.Equals(digest, args[1], StringComparison.OrdinalIgnoreCase))
                            throw new IOException("Recovery script SHA-256 does not match.");

                        string powershell = Path.Combine(Environment.SystemDirectory,
                            "WindowsPowerShell", "v1.0", "powershell.exe");
                        // Windows PowerShell 5.1 needs its console internals to
                        // execute a script. CREATE_NO_WINDOW supplies them without
                        // a visible terminal or an inherited interactive console.
                        var start = new ProcessStartInfo(powershell)
                        {
                            Arguments = "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File \"" + script + "\"",
                            WorkingDirectory = root,
                            UseShellExecute = false,
                            CreateNoWindow = true,
                            RedirectStandardOutput = true,
                            RedirectStandardError = true
                        };
                        using (var output = new FileStream(Path.Combine(root, "recovery-stdout.log"),
                            FileMode.CreateNew, FileAccess.Write, FileShare.Read))
                        using (var errors = new FileStream(Path.Combine(root, "recovery-stderr.log"),
                            FileMode.CreateNew, FileAccess.Write, FileShare.Read))
                        using (Process worker = Process.Start(start))
                        {
                            Write(log, "worker_started pid=" + worker.Id);
                            Task stdout = worker.StandardOutput.BaseStream.CopyToAsync(output);
                            Task stderr = worker.StandardError.BaseStream.CopyToAsync(errors);
                            worker.WaitForExit();
                            Write(log, "worker_exit=" + worker.ExitCode);
                            if (!Task.WaitAll(new[] { stdout, stderr }, TimeSpan.FromSeconds(5)))
                            {
                                Write(log, "worker_output_drain_incomplete");
                                return worker.ExitCode == 0 ? 1 : worker.ExitCode;
                            }
                            return worker.ExitCode;
                        }
                    }
                }
                catch (Exception error)
                {
                    Write(log, "host_error=" + error.GetType().Name + ": " + error.Message);
                    return 1;
                }
            }
        }
        catch (Exception)
        {
            // Never show a modal dialog or console from a scheduled recovery.
            // The task's nonzero exit code also covers an unavailable log path.
            return 1;
        }
    }

    private static void Write(StreamWriter log, string message)
    {
        log.WriteLine(DateTimeOffset.Now.ToString("o", CultureInfo.InvariantCulture) + " " + message);
    }
}
