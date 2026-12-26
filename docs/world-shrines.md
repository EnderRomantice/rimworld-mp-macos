# World 模式的远古遗迹

适用于 macOS 无头专服。已在 RimWorld 1.7.5041 rev1065、RimWorld Multiplayer 0.62、Harmony 3.0.5.0 和 Biotech 组合上验证。玩家无需安装额外 Mod。仓库不分发游戏或工坊程序集。

## 新殖民地

World 模式先生成一张服务器起始地图。玩家另选地块建立殖民地时，原版 `GenStep_ScatterShrines.ShouldSkipMap` 会按非起始地图处理，有 75% 的概率跳过整个生成步骤。联机模组在通用散布步骤上的兼容处理没有覆盖远古遗迹的重写方法。

补丁只在联机模组的 `ColonyStartingMap` 作用域内，且当前游戏和地块都匹配时放行该步骤。保留原版数量、选址和内容判定。地形不足时仍可能没有遗迹。普通二次定居、任务地图、隐藏起始地图和读档不补建。若上游更改此方法或修复兼容问题，先在副本上复核，再决定是否继续启用。

### 安装与撤销

停服期间在仓库根目录构建。需要 .NET 10 SDK，`RW_SERVER_ROOT` 指向已初始化的 World 实例。以下示例只用于首次安装，目标目录已存在会停止。

```bash
(
  set -eu
  umask 077
  root="${RW_SERVER_ROOT:?请先设置实例目录}"
  game="$root/LocalRuntime/RimWorld.app/Contents/MacOS"
  out="$(mktemp -d)"
  dotnet build shrines/WorldShrines.csproj -c Release --artifacts-path "$out" \
    "-p:GameDir=$game" "-p:RestoreSources=$out"
  dir="$root/LocalRuntime/WorldShrines"
  mkdir -m 700 "$dir"
  install -m 600 "$out/bin/WorldShrines/release/WorldShrines.dll" "$dir/"
  shasum -a 256 "$dir/WorldShrines.dll" | cut -d' ' -f1 > "$dir/WorldShrines.sha256"
)
```

使用 `python3 -m rwserver start`。启动器检查文件所有者、权限、校验值和本次游戏进程的安装回执。未安装时保持原行为。校验值用于发现文件变化，不能判断来源是否可信。需停用时，正常停服后将整个 WorldShrines 目录移出 LocalRuntime，再开服。现有建筑和人物均为游戏原生对象，会留在存档中。

## 已有地图的单次补建

启动器永远不会自动改写存档。仓库提供 `Backfill.Run(Map, string)` 供已有服务端管理模块调用，没有提供远程执行端口或通用控制台。没有主线程管理模块的实例只能直接使用新地图功能。

1. 先保存并校验独立备份。核对历史存档，确认该地图从未生成或清理过远古遗迹。若玩家已开过遗迹并清走所有痕迹，仅凭现存物件无法识别。
2. 在隔离副本上，使用管理员模块核对殖民地、地图、地块和派系，进入对应的时钟与派系作用域。在游戏主线程上调用。不得在生成地图、保存、加载、并行结算或其他管理员操作期间执行。
3. 先用 `plan` 获取位置标识。它包含世界种子的数值摘要、地图、地块、坐标和边长，仅保存在私有运维环境。确认后将同一标识传回。写入前会重新选址，位置不符、存在休眠舱或警告时拒绝执行。

```csharp
// 由已加载补丁的服务端管理模块分别调用，map 为已核对的玩家主地图。
string proposed = Backfill.Run(map, "plan");
// 在另一次操作中传入经过审核的 proposed，不能无条件自动确认。
string result = Backfill.Run(map, approvedPlan);
```

补建会在未探索、有顶、完整且无矿物资源的天然岩石内开出 8～12 格见方的密室。避开地图边缘、家区、区域、指定操作和周边人物及建筑。先封墙再清理内部，保留原屋顶，用原版 `interior_ancientTemple` 生成内容并设置接近警告。若随机跳过所有舱位，尝试在空地放置一个原版舱。室内布置、守卫和战利品存在随机差异。

4. 每张图单独执行，检查封闭外墙、迷雾、屋顶、舱内物品、警告与触发器。保存后在独立实例重读验证。正式服操作前重新备份、重新核对位置。写入并非事务，若超时或报错，先检查部分结果，禁止盲目重试。需要回档时先保全后续进度，再按[运维手册](operations.md)处理。

## 回归检查

- 运行 `python3 -B -m unittest discover -s tests -v`，覆盖可选启用、模式隔离、权限、文件完整性和进程回执。C# 编译和游戏内验证需要本地安装。
- 用副本和固定随机种子，在建立殖民地作用域内外分别调用原版远古遗迹跳过判定。匹配地块应全部放行，其他地块和作用域结束后的随机序列应与基线相同。
- 对已有未探索山体的测试图先预览、再补建，检查再次预览被拒绝。保存、停服、重读，确认舱数和成对触发器不变。检查隐藏起始地图和所有非目标地图。
