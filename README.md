# RimWorld Multiplayer · macOS 专服

在 Mac 上运行 General1337 的 [RimWorld Multiplayer](https://steamcommunity.com/sharedfiles/filedetails/?id=3825809806) 联机专服。用一套 Python 命令从本机 Steam 安装创建独立运行目录，管理开服、延迟检查、保存、备份和恢复。

这是社区维护的非官方方案。Mod 随附的专服启动器面向 Windows，本工具直接调用 macOS 版 RimWorld 的无头入口。仓库只提供管理代码、无凭据配置模板和运维手册，游戏、DLC 和 Mod 由使用者自行安装。

## 准备

- 在运行专服的 Mac 上安装 Steam 版 RimWorld 1.7，下载 [Harmony](https://steamcommunity.com/sharedfiles/filedetails/?id=2009463077) 和 [RimWorld Multiplayer](https://steamcommunity.com/sharedfiles/filedetails/?id=3825809806)。等 Steam 下载完成，再正常退出游戏和 Steam。
- 使用普通用户、Python 3.9 或更高版本、Git 和本地 APFS 磁盘。无需安装第三方 Python 包。为游戏副本、存档和备份预留空间。
- 先限制游戏端口的入站范围。默认使用 TCP 29544。私密房间、密码和关闭自动映射都不能替代防火墙。

核对过的组合为 RimWorld 1.7.5041 rev1065、Harmony 3.0.5.0、RimWorld Multiplayer 0.61。其他补丁版本需要自行验证。请按创意工坊 ID 区分名称相近的联机 Mod。

## 第一次开服

在专服所在的 Mac 上执行以下命令。后续命令也从仓库根目录运行。

```sh
git clone https://github.com/EnderRomantice/rimworld-mp-macos.git &&
cd rimworld-mp-macos &&
export RW_SERVER_ROOT="$HOME/Library/Application Support/RimWorldMP-Dedicated" &&
python3 -m rwserver init &&
python3 -m rwserver start &&
python3 -m rwserver status
```

`init` 只创建新目录。默认实例位于 `~/Library/Application Support/RimWorldMP-Dedicated`，独立于游戏客户端和代码仓库。首次启动会等待进程、近期状态和该进程的 TCP 监听都就绪，通常先进入 `gathering` 大厅。已有存档时应核对是否进入预期世界。

在**私密交互终端**运行 `python3 -m rwserver join`，查看加入码和本次配置生成的随机密码。只把连接信息私下发给参与者。客户端启用相同版本和顺序的 Harmony、Core、RimWorld Multiplayer，在「加入多人游戏」里用加入码或可达的地址连接。第一批玩家准备好后即可开始。默认不启用 DLC。

### 选择模式或安装位置

下面是另一套独立实例的示例。按实际位置修改 Steam 库路径，确保目标目录尚不存在。环境变量只影响当前终端及其子进程。

```sh
export RW_SERVER_ROOT="$HOME/Library/Application Support/RimWorldMP-World" &&
python3 -m rwserver init --steamapps "/Volumes/Games/SteamLibrary/steamapps" \
  --colonies World --port 29545 --max-players 6 --name "World server" &&
python3 -m rwserver start
```

| `--colonies` | 玩法 |
| --- | --- |
| `Separate`（默认） | 在同一张地图经营各自的殖民地 |
| `Shared` | 玩家共同经营一个殖民地 |
| `World` | 在世界地图上分别选址 |

每次也可以在子命令前指定 `--root`，例如 `python3 -m rwserver --root "$RW_SERVER_ROOT" status`。它优先于环境变量。多实例必须分开目录和端口。

World 模式可选用[远古遗迹修复](docs/world-shrines.md)，让玩家首次建殖民地时按单人开局规则尝试生成遗迹。已有地图的补建需单独执行。

## 日常命令

| 命令 | 行为 |
| --- | --- |
| `python3 -m rwserver status` | 检查进程、状态时间、游戏端口、在线人数和最近保存时间 |
| `python3 -m rwserver ping` | 查看匿名的游戏内延迟样本，无样本时明确提示 |
| `python3 -m rwserver save` | 请求一次手动保存，等待 Mod 报告新档并检查 XML |
| `python3 -m rwserver backup` | 保存后在 `Backups/` 创建独立副本和 SHA-256 校验记录 |
| `python3 -m rwserver verify "/path/to/backup.rws"` | 离线检查备份和同名的 `.rws.sha256` |
| `python3 -m rwserver stop` | 有玩家在线时取消。正常停服后核对退出进程和回执 |
| `python3 -m rwserver --help` | 查看所有命令，具体参数用 `init --help` 等子命令查询 |

**维护前先备份。** 在线玩家、存档回滚、身份数据和对外转发都需要单独处理。详见[运维手册](docs/operations.md)和[配置与网络](docs/configuration.md)。

## 验证与反馈

```sh
python3 -B -m unittest discover -s tests -v
```

测试用临时目录和模拟数据，不需要安装游戏，不会连接实际服务器。CI 验证安装、进程判断、隐私保护、保存与恢复逻辑。真实开服验收还需要玩家从预期网络加入，完成保存、停服、再启动和进度核对。

反馈问题时请提供系统、游戏及两个 Mod 的版本、操作步骤和脱敏后的报错。请勿上传整个实例目录、配置、状态文件、存档、日志或加入窗口截图。
