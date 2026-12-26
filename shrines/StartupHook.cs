using System.Reflection;
using Waylith;

// Activated only by the dedicated World launcher, never by a client.
public static class StartupHook
{
    public static void Initialize()
    {
        var args = Environment.GetCommandLineArgs();
        if (!args.Contains("-Headless") || !args.Any(x => x.StartsWith("-rwserver="))) return;
        Environment.SetEnvironmentVariable("DOTNET_STARTUP_HOOKS", null);
        _ = Attach();
    }

    static async Task Attach()
    {
        while (EngineApplication.Instance == null) await Task.Delay(100).ConfigureAwait(false);
        EngineApplication.Instance.PrePollEvents += InstallOnEngineThread;
    }

    static void InstallOnEngineThread(EngineApplication app)
    {
        var loaded = AppDomain.CurrentDomain.GetAssemblies();
        if (!loaded.Any(a => a.GetName().Name == "ColonyTogether.Prototype") ||
            !loaded.Any(a => a.GetName().Name == "0Harmony")) return;
        app.PrePollEvents -= InstallOnEngineThread;
        try { ShrinePolicy.Install(); }
        catch (Exception e) { Console.WriteLine($"[world-shrines] FAILED {e.GetBaseException().GetType().Name}"); }
    }
}
