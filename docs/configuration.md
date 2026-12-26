# 配置与网络

[返回首页](../README.md) · [备份与恢复](operations.md)

## 实例与客户端的边界

在专服机器上用普通用户运行。默认实例位于 `~/Library/Application Support/RimWorldMP-Dedicated`。所有相对数据路径都以实例目录为基准。

| 文件或目录 | 用途 |
| --- | --- |
| `LocalRuntime/RimWorld.app` | 从本机游戏复制的运行副本，附带指定的两个创意工坊项目 |
| `Config/ModsConfig.xml` | 按 Harmony → Core → RimWorld Multiplayer 启用，独立于客户端 |
| `server.json` | 实例的私有配置，含密码，可能还含管理员身份 |
| `server-status.json` | Mod 写入的当前状态，含会话、玩家和加入信息 |
| `server-commands.txt` | Mod 读取并删除的指令文件。不要手动追加或与其他工具并发写入 |
| `Saves/`、`Backups/` | 游戏轮换存档和额外保留的独立备份 |
| `console.log`、`server.log` | 游戏进程输出与 Mod 日志，只在受信任的环境中查看 |

工具从运行副本的 `Contents/MacOS` 目录执行游戏，将 `-Headless`、`-savedatafolder` 和 `-rwserver` 作为独立参数传递。游戏和 Mod 的版本随初始化时的本地安装确定。Steam 更新不会主动刷新这个副本。实例不应放在云同步目录或仓库内。

## 配置项

[公开模板](../rwserver/server.example.json)只展示结构。模板里的密码留空，`init` 为每个实例独立生成随机密码。直接拿模板启动会被拒绝。请先正常停服，私下备份配置，再编辑实例中的标准 JSON。保持目录权限 `700`、文件权限 `600`，不要把密码放在命令行或仓库里。

| 字段 | 默认值与含义 |
| --- | --- |
| `Settings.ServerName` | 房间显示名，避免填写个人信息 |
| `Settings.Port` | TCP 29544，可选 1024–65535。需与本机监听、转发目标一致 |
| `Settings.MaxPlayers` / `MinPlayers` | 默认最多 8 人、最少 1 人。上限可设 2–16，最少人数不能超过上限。达到人数后还需要玩家准备好 |
| `Settings.Colonies` | 新世界默认 `Separate`。修改旧存档的玩法前先在独立副本验证 |
| `Settings.Visibility` / `Settings.LanDiscovery` | 默认 `Private`，关闭局域网发现。工具要求保持私密可见性 |
| `Settings.Spectators` / `Settings.Cheats` | 默认关闭旁观和作弊。游戏内权限与操作系统账户权限相互独立 |
| `Address` | 对外通告地址。留空由 Mod 选择，可能触发外部地址探测。它不控制监听网卡 |
| `OpenRouterPort` / `SteamRelay` | 工具要求两者均为 `false`。不会主动修改路由器或创建隧道 |
| `Load` | `latest` 由 Mod 选择可续玩的存档，无档时进入新世界流程。也可填 `Saves/` 中不带扩展名的存档名。为避免意外开新世界，工具拒绝空值 |
| `AutosaveMinutes` | 默认每 10 分钟自动保存，0 表示停用，最大 1440 |
| `KeepAutosaves` / `KeepSaves` | 默认保留 5 个自动档、10 个手动及停服档。范围分别为 1–100 和 1–1000。独立备份不受这两个值管理 |
| `KeepRunningEmpty` | 默认 `false`，无人时暂停世界，进程仍存在 |
| `RestartOnModUpdate` / `ColonyThreads` | 默认关闭自动重启和实验性多线程 |

## 远程管理

使用已有 SSH 配置和主机密钥校验。假设 SSH 别名为 `game-host`，仓库克隆在远端主目录下，使用默认实例。自定义实例需要在远端命令中同样指定 `--root`。

```sh
ssh -T -o BatchMode=yes -o ConnectTimeout=10 game-host \
  'cd "$HOME/rimworld-mp-macos" && python3 -m rwserver status'
```

管理工具没有 Web 面板或常驻管理端口。查看加入信息时请直接登录受信任的交互终端，避开录屏、共享窗口和自动化日志。普通状态输出不会显示密码、加入码或玩家名。

## 连通性检查

1. 在服务端确认 `status` 显示正确端口和 `gathering` 或 `playing`。这一步只能证明本机进程在监听。
2. 从可信局域网客户端用实际主机地址测试。以下使用示例主机名，替换为可解析的地址和实际端口。
   ```sh
   nc -vz -w 5 game-host.local 29544
   ```
3. 需要外部访问时，优先使用已有可信网络。若使用端口转发，仅将指定 TCP 游戏入口映射到实例端口，限制来源，单独记录外部主机、端口和回退方法。私有房间不限制网络层连接。不要转发 SSH、管理面板或其他服务。
4. 核对加入码通告的地址是否与客户端实际入口相符。外部端口不同或自动探测不准时，在游戏的地址连接选项填写实际入口。不要把 TCP 探测成功当成完成联机验证。
5. 从目标网络实际加入，核对密码、地图、角色和版本，再查看 `ping` 的游戏内延迟样本。测量中转链路时分别记录客户端到节点、节点到服务器的时间和方向。没有样本时无法判断延迟。

关闭外部访问时，撤销该实例专用的映射并从外部复测。停止游戏不会自动清除手动创建的转发规则。
