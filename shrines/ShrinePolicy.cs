using System.Reflection;
using RimWorld;
using RimWorld.Planet;
using Verse;

public static class ShrinePolicy
{
    const string Owner = "rwserver.world.starting-shrines";
    const BindingFlags Instance = BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public;
    static FieldInfo current = null!, game = null!, tile = null!;

    public static void Install()
    {
        var loaded = AppDomain.CurrentDomain.GetAssemblies();
        var mp = loaded.Single(a => a.GetName().Name == "ColonyTogether.Prototype");
        var scope = mp.GetType("ColonyTogether.ColonyStartingMap", true)!;
        current = scope.GetField("current", BindingFlags.Static | BindingFlags.NonPublic | BindingFlags.Public)!;
        game = scope.GetField("game", Instance)!;
        tile = scope.GetField("tile", Instance)!;
        var target = typeof(GenStep_ScatterShrines).GetMethod("ShouldSkipMap", Instance | BindingFlags.DeclaredOnly, [typeof(Map)]);
        if (current.FieldType != scope || game.FieldType != typeof(Game) || tile.FieldType != typeof(PlanetTile)
            || target?.ReturnType != typeof(bool)) throw new NotSupportedException("Unsupported map generation API");

        var harmony = loaded.Single(a => a.GetName().Name == "0Harmony");
        var api = harmony.GetType("HarmonyLib.Harmony", true)!;
        var descriptor = harmony.GetType("HarmonyLib.HarmonyMethod", true)!;
        var info = api.GetMethod("GetPatchInfo", [typeof(MethodBase)])!;
        bool Installed() => info.Invoke(null, [target]) is { } patches &&
            ((IEnumerable<string>)patches.GetType().GetProperty("Owners")!.GetValue(patches)!).Contains(Owner);
        if (Installed()) return;
        var patch = descriptor.GetConstructor([typeof(MethodInfo)])!.Invoke([typeof(ShrinePolicy).GetMethod(nameof(BeforeSkip))]);
        api.GetMethods().Single(m => m.Name == "Patch" && m.GetParameters().Length == 5)
            .Invoke(Activator.CreateInstance(api, [Owner]), [target, patch, null, null, null]);
        if (!Installed()) throw new InvalidOperationException("Missing shrine prefix");
        Console.WriteLine($"[world-shrines] installed pid={Environment.ProcessId}");
    }

    // Only the MP founding scope for this game and tile. Ordinary settlements,
    // quests and the server's hidden start map keep the original RNG sequence.
    public static bool BeforeSkip(Map __0, ref bool __result)
    {
        var scope = current.GetValue(null);
        if (scope == null || !ReferenceEquals(game.GetValue(scope), Current.Game) ||
            (PlanetTile)tile.GetValue(scope)! != __0.Tile || __0.IsStartingMap) return true;
        __result = false;
        return false;
    }
}
