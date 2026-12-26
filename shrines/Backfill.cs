using RimWorld;
using RimWorld.BaseGen;
using Verse;

// Explicit maintenance operation, never called by the startup hook.
// The caller must enter the selected colony's faction and clock on the engine thread.
public static class Backfill
{
    static IEnumerable<Thing> Pods(Map map) =>
        map.listerThings.ThingsOfDef(ThingDefOf.AncientCryptosleepCasket);

    static bool SafeRock(Map map, IntVec3 c)
    {
        if (!c.Fogged(map) || !c.Roofed(map) || map.areaManager.Home[c] ||
            map.zoneManager.ZoneAt(c) != null || c.GetTerrain(map).IsWater ||
            !c.GetTerrain(map).affordances.Contains(TerrainAffordanceDefOf.Heavy)) return false;
        var things = c.GetThingList(map);
        return things.Count == 1 && things[0] is Mineable rock &&
            rock.def.building.isNaturalRock && !rock.def.building.isResourceRock &&
            rock.Faction == null && rock.HitPoints == rock.MaxHitPoints &&
            !map.designationManager.AllDesignationsAt(c).Any() &&
            !map.designationManager.AllDesignationsOn(rock).Any();
    }

    static bool ClearBuffer(Map map, CellRect rect)
    {
        foreach (var c in rect.ExpandedBy(4).Cells)
        {
            if (!c.InBounds(map) || map.areaManager.Home[c] || map.zoneManager.ZoneAt(c) != null ||
                map.designationManager.AllDesignationsAt(c).Any()) return false;
            foreach (var t in c.GetThingList(map))
                if (t.Faction != null || t is Pawn or Blueprint or Frame ||
                    t.def.IsBuildingArtificial || map.designationManager.AllDesignationsOn(t).Any()) return false;
        }
        return true;
    }

    // A fully fogged square, at most ten cells across inside so its walls support the roof.
    static CellRect Choose(Map map)
    {
        var side = new int[map.Size.x + 1, map.Size.z + 1];
        CellRect best = CellRect.Empty;
        for (int z = 1; z <= map.Size.z; z++)
        for (int x = 1; x <= map.Size.x; x++)
        {
            if (!SafeRock(map, new IntVec3(x-1, 0, z-1))) continue;
            int n = side[x,z] = 1 + Math.Min(side[x-1,z-1], Math.Min(side[x-1,z],side[x,z-1]));
            for (int size = Math.Min(n, 12); size >= 8 && size > best.Width; size--)
            {
                var candidate = new CellRect(x-size, z-size, size, size);
                if (candidate.minX < 12 || candidate.minZ < 12 ||
                    candidate.maxX >= map.Size.x-12 || candidate.maxZ >= map.Size.z-12 ||
                    !ClearBuffer(map, candidate)) continue;
                best = candidate;
                if (size == 12) return best;
                break;
            }
        }
        if (best.IsEmpty) throw new InvalidOperationException("No safe fogged rock rectangle");
        return best;
    }

    public static string Run(Map map, string approval)
    {
        if (Current.ProgramState != ProgramState.Playing || LongEventHandler.AnyEventNowOrWaiting ||
            map.IsStartingMap || map.generatorDef != MapGeneratorDefOf.Base_Player ||
            map.ParentFaction != Faction.OfPlayer || !map.IsPlayerHome ||
            !BaseGen.symbolStack.Empty || BaseGen.globalSettings.map != null)
            throw new InvalidOperationException("Wrong map, faction or engine state");
        if (Pods(map).Any() || map.listerThings.ThingsOfDef(ThingDefOf.SignalAction_Letter)
            .OfType<SignalAction_Letter>().Any(t => t.letterMessageKey == "AncientShrineWarning"))
            throw new InvalidOperationException("Existing shrine or warning");
        var rect = Choose(map);
        string plan = $"{Find.World.info.Seed:X8}.{map.uniqueID}.{map.Tile.tileId}.{rect.minX}.{rect.minZ}.{rect.Width}";
        if (approval == "plan") return plan;
        if (approval != plan) throw new InvalidOperationException("Site changed; review a new plan");
        using var rand = Rand.Block(Gen.HashCombineInt(Find.World.info.Seed, map.Tile.tileId));
        var inside = rect.ContractedBy(1);
        var blocks = ThingDefOf.BlocksGranite;
        foreach (var c in rect.EdgeCells)
        {
            var wall = ThingMaker.MakeThing(ThingDefOf.Wall, blocks);
            c.GetEdifice(map).Destroy(DestroyMode.Vanish);
            GenSpawn.Spawn(wall, c, map);
        }
        foreach (var c in inside.Cells)
        {
            c.GetEdifice(map).Destroy(DestroyMode.Vanish);
            map.terrainGrid.SetTerrain(c, TerrainDefOf.AncientConcrete);
        }
        if (!rect.Cells.All(c => c.Fogged(map) && c.Roofed(map)) ||
            !rect.EdgeCells.All(c => c.GetEdifice(map)?.def == ThingDefOf.Wall))
            throw new InvalidOperationException("Shell check failed; inspect before continuing");

        var rp = new ResolveParams { rect = inside, disableSinglePawn = true, disableHives = true,
            wakeSleepingMechanoidsOnUnfogged = true };
        if (Find.Storyteller.difficulty.peacefulTemples) rp.podContentsType = (PodContentsType)1;
        BaseGen.globalSettings.map = map;
        try
        {
            BaseGen.symbolStack.Push("interior_ancientTemple", rp);
            BaseGen.Generate();
            // The vanilla group can skip every slot in a small room. Never wipe loot or guards.
            if (!Pods(map).Any())
            {
                var cell = inside.ContractedBy(1).Cells.First(c => c.GetThingList(map).Count == 0 &&
                    (c + IntVec3.East).GetThingList(map).Count == 0);
                RoomGenUtility.SpawnCryptoCasket(cell, map, Rot4.East,
                    Find.UniqueIDsManager.GetNextAncientCryptosleepCasketGroupID(),
                    rp.podContentsType ?? Gen.RandomEnumValue<PodContentsType>(true),
                    ThingSetMakerDefOf.MapGen_AncientPodContents);
            }
        }
        finally { BaseGen.globalSettings.map = null; }
        AddWarning(map, rect);
        if (!Pods(map).Any() || !Pods(map).All(p => inside.Contains(p.Position) && p.Position.Fogged(map)))
            throw new InvalidOperationException("Check shrine contents manually; do not retry");
        return $"map={map.uniqueID} size={rect.Width} pods={Pods(map).Count()}";
    }

    static void AddWarning(Map map, CellRect rect)
    {
        var tag = $"ancientTempleApproached-{Find.UniqueIDsManager.GetNextSignalTagID()}";
        var trigger = (RectTrigger)ThingMaker.MakeThing(ThingDefOf.RectTrigger);
        trigger.signalTag = tag;
        trigger.Rect = rect.ExpandedBy(1);
        trigger.destroyIfUnfogged = true;
        GenSpawn.Spawn(trigger, rect.CenterCell, map);
        var letter = (SignalAction_Letter)ThingMaker.MakeThing(ThingDefOf.SignalAction_Letter);
        letter.signalTag = tag;
        letter.letterDef = LetterDefOf.ThreatBig;
        letter.letterLabelKey = "LetterLabelAncientShrineWarning";
        letter.letterMessageKey = "AncientShrineWarning";
        GenSpawn.Spawn(letter, rect.CenterCell, map);
    }
}
