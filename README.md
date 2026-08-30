# QKZM-Minecraft-Server-Start
KGMCQD 是一款专为 Minecraft 服务器管理员 设计的轻量级图形化工具，集成了服务器核心下载、一键启动、模组/插件管理、自动备份、联机（陶瓦）以及资源监控等实用功能。无论是新手服主还是资深运维，都能通过简洁的界面高效管理你的服务器

# 作者：kgdream
# 许可证：GNU General Public License v3.0 + kgdream 附加条款
# 当前版本：（请到网盘查看）

# 下载链接：https://qkzm.lanzouu.com/b0188grk4b
# 提取码：qkzm
# 下载链接：https://qkzm.lanzouu.com/b0188grk4b
# 提取码：qkzm
# 下载链接：https://qkzm.lanzouu.com/b0188grk4b
# 提取码：qkzm
# 下载链接：https://qkzm.lanzouu.com/b0188grk4b
# 提取码：qkzm

# ✨ 主要功能
服务器核心管理
一键下载主流核心（Vanilla、Forge、Fabric、NeoForge、Quilt、Purpur、BungeeCord、Geyser），自动识别可用版本，支持搜索与筛选。

# 模组 / 插件 / 整合包下载
内置 Modrinth、CurseForge 镜像、SpigotMC 等源，支持多条件搜索（名称、MC版本、加载器），点击即可下载至服务器对应目录（mods/ 或 plugins/）。

# 服务器启动与监控
自动选择已安装的 JDK，支持自定义内存分配和 JVM 参数；启动后实时显示控制台输出，并监控 CPU、内存、网络带宽及在线玩家列表。

# 联机（陶瓦）集成
基于 Terracotta（陶瓦）实现局域网穿透联机，一键开启房间，自动广播服务器端口，生成房间号供好友加入。

# 备份与恢复
支持手动或自动（服务器停止时）备份 world 文件夹，可指定备份路径，并在任务管理器中显示进度。

# 界面主题自定义
浅色 / 深色模式随心切换，边框颜色可调，所有控件统一圆角，视觉舒适。

# 📦 下载与安装
方式一：下载预编译的可执行文件（推荐）
前往 Releases 下载最新版 KGMCQD.exe，双击即可运行，无需安装任何依赖。

# ⚠️ 程序目录下会自动生成 kgmcqd.txt 配置文件，请勿删除，否则可能导致配置丢失。

# 方式二：从源码运行
需要 Python 3.8+ 及 PyQt5 依赖。

bash
git clone https://github.com/kgdream/KGMCQD.git
cd KGMCQD
pip install -r requirements.txt
python KGMCQD.py
🚀 快速使用指南
# 1. 下载服务器核心
进入 下载 → 服务器 标签，选择核心类型（如 Vanilla），点击展开版本列表，选中所需版本后点击 下载。下载完成后，核心文件会自动保存到 server/<核心类型>/<版本号>/ 目录。

# 2. 启动服务器
切换到 启动 页面，点击 版本选择 选择已下载的核心文件，然后点击 JDK选择 选择已安装的 JDK（bin 目录）。
根据需要勾选内存分配模式（自动/自定义），设置 JVM 参数，最后点击 启动 即可。服务器日志会实时显示在右侧控制台。

# 3. 安装模组 / 插件
进入 下载 → mod / 插件，搜索你需要的资源，点击项目卡片进入详情页，选择适配的版本后点击 下载，文件会自动存入当前服务器的 mods/ 或 plugins/ 文件夹。

# 4. 开启联机
确保服务器已启动，切换到 联机 页面，点击 开启联机。工具会自动扫描本地陶瓦程序（需要提前将 terracotta.exe 放入程序目录），创建房间并显示房间号。复制房间号发送给好友，他们即可通过陶瓦客户端加入。

# 5. 备份存档
在 启动 页面点击 一键备份，工具会压缩当前服务器的 world 文件夹（包括 world_* 开头的所有子存档）到 BF/ 目录（可自定义路径）。备份进度会显示在 下载管理器 中。

# 🛠 常见问题
Q：启动时提示“未找到 JDK”，如何解决？
A：在 下载 → JDK 页面选择你需要的版本（如 JDK 17），点击下载，工具会自动解压到 jdk/jdk-17/ 目录。下载完成后，返回启动页重新选择该 JDK 即可。

Q：控制台输出乱码怎么办？
A：请确保服务器启动参数中添加 -Dfile.encoding=UTF-8，可在 设置 → 启动 的“JVM 参数”框中填入。

Q：联机时提示“陶瓦程序未找到”？
A：你需要从 Terracotta 官网 下载 terracotta.exe，并将其放到 KGMCQD 程序所在的目录（或 terracotta/ 子目录中），然后重新点击“开启联机”。

Q：下载模组时提示“请先选择服务器核心”？
A：为了准确将模组放入正确的 mods 文件夹，你需要先在 启动 页面选择一个已下载的核心（即完成核心选择）。此后下载的模组会自动归类到该核心对应的服务器目录。

# 🤝 贡献与反馈
欢迎提交 Issue 和 Pull Request！

如果你发现了 Bug 或有改进建议，请到 Issues 提出。

如果你希望参与开发，请先阅读 CONTRIBUTING.md（如有）。

# 📄 许可证
本项目采用 GNU General Public License v3.0 并附加 kgdream 软件许可附加条款（详见 license.txt）。

关键约定
修改自由：你可以在 GPL-3.0 框架下对源代码进行任意修改，并自由重新命名、分发，无需保留原作者署名。

换皮禁止：严格禁止 仅修改界面文字、图标、版本号等非代码层面内容，而未对源代码进行任何实质性修改，即以“新软件”名义发布的行为。此行为被视为侵权，原作者保留追究法律责任的权利。

完整协议文本请查看项目根目录下的 license.txt 文件。

# 🙏 致谢
Mojang 提供游戏及版本清单 API

Modrinth、CurseForge 提供模组/插件数据

Terracotta 提供联机穿透方案

所有开源库和镜像源维护者

KGMCQD – 让 Minecraft 服务器管理更轻松。
如本工具对你有帮助，欢迎给个 ⭐Star 支持作者！
