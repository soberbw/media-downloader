# 测试

## 一条命令

```bash
# 在仓库根目录
python tests/run_all.py --core     # 核心集，十几秒，CI 每次跑这个
python tests/run_all.py            # 离线组，不联网不开窗口
python tests/run_all.py --all      # 全跑（会真联网、真下载、开浏览器，慢）
python tests/run_all.py --only seg # 只跑文件名含 seg 的
python tests/run_all.py --list     # 看清单和分组
```

- 退出码 `0` = 全过，`1` = 有失败。
- 末行固定是 `SELFTEST_OK passed=N skip=M total=T` 或
  `SELFTEST_FAILED count=N passed=M skip=K total=T`，方便 grep 和 CI 判读。
- 单个测试默认 180 秒超时，`--timeout 300` 可改。

用便携版 runtime 跑也行（它有 yt-dlp 等依赖）：

```bash
"D:/Desktop/音视频下载器/程序/runtime/python.exe" tests/run_all.py
```

## 三个分组

| 分组 | 内容 | 什么时候跑 |
|---|---|---|
| 核心 `--core` | 7 个纯逻辑测试，13 秒 | 每次 push（CI），每次改代码前后 |
| 离线（默认） | 核心 + 图标测试（要 Pillow），不联网 | 本地提交前 |
| 全量 `--all` | 60 个，含真联网/真下载/GUI | 发版前，或改动涉及搜索/下载/登录时 |

需要外网、真实账号、浏览器的测试**故意不进 CI**——它们会因为网络抖动随机失败，
一旦随机失败，门禁就失去意义了。这类测试放在下面的手工回归清单里。

## 核心测试覆盖什么

| 用例 | 覆盖内容 | 为什么值得测（真实出过的事） |
|---|---|---|
| `test_intent.py` | 模糊关键词不硬判成视频/音乐；强提示保留；来源清理；空输入 | 「告白气球」被硬判成视频、搜出来全是视频 |
| `test_engines.py` | 前一个引擎挂了后一个接上；取消能停；登录墙自动换引擎；致命错保留用户文件；全失败要报错 | 用户贴的是好链接却下不了，且看不出原因 |
| `test_seg_download.py` | 分片正确性（SHA 比对）、不支持 Range 自动回退、续传复用、**取消后立刻停手**、普通地址默认不分片（27 项） | 分片引擎第一版「块认领没占位」，5 线程抢同一块，既重复下载又把并发退化成一前一后 |
| `test_zip_gbk.py` | zip 内中文名按 GBK 存 | 好压/360/资源管理器无视 UTF-8 标志位，解压全乱码 |
| `test_updater_icon.py` | 换图标后让桌面重读 | 别人更新完还是旧图标 |
| `test_icon_once.py` | 每版本首次启动补刷一次，同版本不重复，失败不影响启动 | 每次启动都刷桌面会闪 |
| `test_ext_guide.py` | 扩展安装引导的拖拽 + 三步图文、首页横幅 / 3 步引导弹窗、`setup_ext` 单步动作 | 引导步骤和实际扩展行为对不上 |
| `test_ext_banner_ui.py` | 真浏览器：未装横幅 2.5 秒后出现、一键安装 3 步弹窗、按钮 toast、连上自动关、先不装本次隐藏 | 提醒藏太深没人看见 / 闪一下误伤老用户 |
| `test_creator.py` | 创作者主页解析：B站 `arc/search` 被 -799 / -352 限流时自动走 `recArchivesByKeywords` 备用通道（含关键词 / 分页 / 排序提示）、`acc/info` 被拦用 `card` 兜底、风控重试、多平台搜索卡片、抖音参数精简与 a_bogus 顺序 | 主页老被风控空着 / 抖音只回 10 条翻不了页 |
| `test_creator_home_ui.py` | 真浏览器：按名字搜出 B站 / 抖音 / YouTube 三平台主页卡片、整卡可点「进入主页」、主页头有头像 / 粉丝、「下载全部作品」自动翻完剩余页并按 url 去重全选加入 | 搜到的只有作品没有主页 / 得一条条手动勾 / 翻页出现重复 |
| `test_one_box_ui.py` | 真浏览器：「链接下载」打名字回车自动切「搜索」并出结果；搜名字上方给「可能是博主主页」卡片（名字对不上的不凑数）、点卡片进合集页；「搜索」框敲 / 粘链接自动按链接路由 | 三个框该粘哪个老让人犯蒙 / 网址被当关键词搜 / 找出作品却找不到 TA 的主页 |
| `test_icon_brand.py` | 桌面母版/扩展图标/favicon 同源（需 Pillow） | 三处各画各的，任务栏和插件卡片里又糊又丑 |

## 写新测试的约定

1. 文件名 `tests/test_<主题>.py`，能被 `run_all.py` 自动发现。
2. 从**仓库根目录**跑，需要 import 就自己加路径：
   ```python
   sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
   ```
3. 不联网、不开窗、不依赖账号的，才写进 `run_all.py` 的 `CORE` 或 `OFFLINE`。
   要联网的在 `SKIP_REASON` 里写清为什么。
4. 结尾打印一句明确结论（`ALL PASS` / `全部通过` / `结果: N 通过 / 0 失败`）。
   runner 优先认这些标记——因为有些测试会**故意**打印断线堆栈，不能当失败。
5. 失败就用 `assert` 或 `sys.exit(1)`，不要只打印一行 FAIL 然后正常退出。

## 手工回归清单（发版前）

自动测试覆盖不到真实站点和窗口，这几件事必须人来点：

1. **网盘大文件**：粘夸克/百度直链下 ≥500MB，中途暂停再继续，确认从断点接上、文件能播。
2. **普通视频**：贴一个 B 站/YouTube 链接，确认单连接下载正常（这类地址**不分片**是设计如此）。
3. **音乐**：搜一首歌 → 试听 → 播完播放条自动淡出 → 再切类别不应重新搜同一关键词。
4. **电子书**：搜一本 → 下载 → 打开确认不是 0 字节。
5. **「打开」按钮**：任务完成后点「打开」，应跳到下载文件夹**并选中**那个文件。
6. **播放条**：手动 ✕ 能立刻关；切「全部/失败/已完成」页面不上下跳。
7. **无感更新**：旧版开着 → 等后台下完 → 关闭软件再开，版本应已更新且没有弹窗打断。

## CI

`.github/workflows/test.yml`：push 到 main 和 PR 时，在 `windows-latest` 上跑
`python tests/run_all.py --core`。红了就是核心逻辑坏了，先修再谈发版。

两个要点：
- **不装任何第三方包**。核心测试链路上的 `intent / core / engines / updater / login / paths`
  只 import 标准库，所以 CI 里没有 `pip install` 这一步，跑一次约 13 秒。
- **Python 版本锁 3.13**，与便携版 runtime 一致。`test_zip_gbk` 验证的是 3.13 才有的
  行为（zipfile 强制置 UTF-8 标志位），换成 3.12 就测不出真实问题。

发版包由 `.github/workflows/macos-dmg.yml` 在推 tag 时构建，与测试互不影响。
