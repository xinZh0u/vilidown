# vilidown

B站音视频下载工具(CLI)，支持分P与画质选择。

支持普通视频、分P、番剧、DASH 音视频分离流合并，并可按输出扩展名自动下载音频或视频。

## 环境要求

- Python 3.10+
- ffmpeg（必须，用于合并/转码）
- 无第三方 Python 依赖，全部使用标准库

## 安装

Linux / macOS：

```bash
sudo ./install.sh
```

Windows（PowerShell）：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1
```

脚本会安装：

- `/usr/local/lib/vilidown/`：程序文件、Python 包和语言文件
- `/usr/local/bin/vilidown`：全局命令

安装完成后可直接使用：

```bash
vilidown --version
```

如果不想使用 `sudo`，可以安装到当前用户的 `~/.local`：

```bash
./install.sh --user
```

自定义安装前缀：

```bash
sudo PREFIX=/usr ./install.sh
```

卸载：

```bash
sudo ./uninstall.sh
```

用户目录安装的卸载方式：

```bash
./uninstall.sh --user
```

自定义前缀安装的卸载方式：

```bash
sudo PREFIX=/usr ./uninstall.sh
```

未安装时也可以在项目目录直接运行 `./vilidown`。

## 使用

```bash
vilidown -i "https://www.bilibili.com/video/BVxxxxxxxxxx" \
         -v 1080p30 -a best -o "./music/*.mp3"
```

也可以直接输入编号：

```bash
vilidown -i "BVxxxxxxxxxx" -v 1080p60 -a best -o "./videos/*.mp4"
```

### 参数

| 参数 | 说明 |
| --- | --- |
| `-i, --input` | 必填。视频链接、BV/av 号、番剧 ep/ss 链接、b23.tv 短链 |
| `-v, --video` | 视频清晰度/帧率，默认 `1080p30`；可写 `1080p60`、`720p`、`4k`、`best`、`none` |
| `-a, --audio` | 音频质量，默认 `best`；可写 `192k`、`132k`、`64k`、`flac`、`dolby`、`none` |
| `-o, --output` | 必填。输出文件名模板，`*` 会替换为视频名或分 P 名 |
| `-p, --page` | 选择分 P：`1`、`4-26`、`all`，从 1 开始；默认全部 |
| `--cookie` | 登录 Cookie 字符串，高清晰度/会员番剧需要 |
| `--cookie-file` | Netscape 格式 Cookie 文件 |
| `--ffmpeg` | 指定 ffmpeg 路径 |
| `--list-formats` | 只列出可用清晰度和音质 |
| `--no-overwrite` | 输出文件已存在时跳过 |
| `--no-progress` | 不显示下载进度 |
| `--watermark` | `auto` 自动检测并去除右上角默认水印，`none` 不处理 |
| `--watermark-box` | 手动指定水印区域 `X,Y,W,H` |
| `--watermark-preview` | 保存水印检测预览图 |
| `-l, --lang` | 界面语言：`zh-Hans`、`zh-Hant`、`en`；默认根据系统语言自动选择 |

### 多语言

支持简体中文、繁体中文和英语，默认读取系统语言环境变量（`LC_ALL`、`LC_MESSAGES`、`LANG`、`LANGUAGE`）。

```bash
vilidown --lang zh-Hans -i "BVxxxxxxxxxx" -o "./videos/*.mp4"
vilidown --lang zh-Hant -i "BVxxxxxxxxxx" -o "./videos/*.mp4"
vilidown --lang en      -i "BVxxxxxxxxxx" -o "./videos/*.mp4"
```

`--help` 和错误提示也会使用所选语言，例如：

```bash
vilidown --lang en --help
```

### 分 P 选择

```bash
vilidown -i "BVxxxxxxxxxx" -p 1    -o "./videos/*.mp4"   # 只下第 1 P
vilidown -i "BVxxxxxxxxxx" -p 4-26 -o "./videos/*.mp4"   # 下第 4 到 26 P
vilidown -i "BVxxxxxxxxxx" -p all  -o "./videos/*.mp4"   # 全部
```

不写 `-p` 时默认下载全部；如果输入链接里带 `?p=N`，则会兼容地只下载该分 P。`-p` 的优先级最高。

### 输出格式判断

- 扩展名是音频（`.mp3` / `.m4a` / `.flac` / `.wav` / `.opus` 等）：只下载音轨并转成对应格式。
- 扩展名是视频（`.mp4` / `.mkv` / `.webm` 等）：下载视频轨和音频轨，再合并/转码。
- `-v none`：输出不含视频。
- `-a none`：输出不含音频（音频格式下会直接报错）。
- 多 P 时 `*` 使用分 P 名；单 P 时使用视频标题。
- CDN 返回 403/567 时会自动重试并切换备用镜像主机。

### 去水印

只针对 B 站右上角默认水印，即 UP 主名称 + bilibili 标识。默认不处理。

```bash
# 自动检测并去除
vilidown -i "BVxxxxxxxxxx" -o "./videos/*.mp4" --watermark auto

# 同时保存检测框预览图
vilidown -i "BVxxxxxxxxxx" -o "./videos/*.mp4" \
  --watermark auto --watermark-preview

# 自动检测失败时，手动指定区域 X,Y,W,H
vilidown -i "BVxxxxxxxxxx" -o "./videos/*.mp4" \
  --watermark-box 480,5,160,35
```

说明：

- 检测基于抽帧、边缘持续性和右上角位置，不引入 OpenCV/PyTorch
- 只适合静态右上角水印，移动水印/动态 Logo 不支持
- 去水印会重新编码视频，不能直接复制视频流
- 使用 ffmpeg `delogo` 插值填补，复杂背景上会留下模糊或涂抹感
- 自动检测置信度低时会跳过，避免误删画面内容
- 预览图保存为 `<输出名>.watermark.png`
- 手动坐标以实际输出视频的分辨率为准，可先用预览图确认位置

## Cookie（可选）

普通 1080P 以下一般不需要 Cookie。1080P+、4K、会员番剧等通常需要登录：

```bash
vilidown -i "BVxxxxxxxxxx" -o "./videos/*.mp4" \
  --cookie "SESSDATA=xxxx; bili_jct=xxxx; buvid3=xxxx"
```

也可以导出 Netscape 格式的 `cookies.txt`：

```bash
vilidown -i "BVxxxxxxxxxx" -o "./videos/*.mp4" --cookie-file cookies.txt
```

## 代码结构

```
install.sh                # Linux / macOS 安装脚本
uninstall.sh              # Linux / macOS 卸载脚本
install.ps1               # Windows 安装脚本
README.md                 # 使用说明
vilidown                  # 可执行入口
vilidown_cli/
├── cli.py                # 命令行参数与整体流程
├── config.py             # 常量、接口地址、扩展名、清晰度编号
├── errors.py             # 统一异常类型
├── i18n.py               # 多语言加载、语言检测与翻译函数
├── locales/              # 语言文件
│   ├── zh-Hans.json      # 简体中文
│   ├── zh-Hant.json      # 繁体中文
│   └── en.json           # 英语
├── utils.py              # 类型转换、Cookie、大小格式化
├── models.py             # Stream / Page 数据结构
├── http_client.py        # HTTP、Cookie、buvid、重试
├── input_parser.py       # 链接解析与 -p 分 P 选择
├── api.py                # B 站视频/番剧/playurl 接口
├── quality.py            # 清晰度/音质选择
├── downloader.py         # 下载、断点续传、durl 合并
├── ffmpeg_utils.py       # ffmpeg 命令构建与执行
├── watermark.py          # 右上角水印检测与 delogo 去除
├── naming.py             # 输出文件名处理
└── task.py               # 单个分 P 的完整下载编排
```

## License

MIT License，详见 [LICENSE](LICENSE)。
