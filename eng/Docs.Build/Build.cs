using System.Diagnostics;
using Nuke.Common;

internal sealed class Build : NukeBuild
{
    public static int Main()
    {
        Environment.SetEnvironmentVariable("NUKE_TELEMETRY_OPTOUT", "1");
        return Execute<Build>(build => build.Verify);
    }

    private Target Verify => _ => _
        .Description("Audit all tracked paths and run every document check.")
        .Executes(() => CheckDocuments("--all"));

    private Target Event => _ => _
        .Description("Select checks from the checked-out pull request or branch push.")
        .Executes(() => CheckDocuments("--install-dependencies"));

    private static void CheckDocuments(string mode)
    {
        var start = new ProcessStartInfo("python3")
        {
            WorkingDirectory = RootDirectory,
            ArgumentList = { "eng/ci/run.py", mode }
        };
        using var process = Process.Start(start) ?? throw new InvalidOperationException("Cannot start python3.");
        process.WaitForExit();
        if (process.ExitCode != 0)
            throw new InvalidOperationException($"Document checks failed with exit code {process.ExitCode}.");
    }
}
