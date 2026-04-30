# 本地鼠标键盘自动化脚本

这个工具只面向已授权的本地软件操作。`jitter_seconds` 随机抖动只用于本地软件响应容错、等待窗口加载、避免固定时间造成操作冲突。

## 安装依赖

```powershell
py -3 -m pip install -r requirements-macro.txt
```

只做配置检查或 dry-run 时不需要安装依赖。

## 常用命令

双击图形启动器：

```powershell
py -3 scripts\macro_launcher.py
```

打包为 exe：

```powershell
powershell -ExecutionPolicy Bypass -File .\build_macro_exe.ps1
```

生成后双击：

```text
dist\LocalMacroRunner.exe
```

新版图形界面采用更接近罗技鼠标宏的方式：

1. `新建宏`
2. `加载文件`
3. `开始录制`
4. 到目标软件里操作鼠标和键盘
5. 点左上角可拖动小窗里的 `停止录制`
6. 在中间的动作列表检查步骤
7. 点 `预演`
8. 点 `播放`

右侧 `添加步骤` 可以添加按键、组合键、输入文本和等待。点击 `按键` 后直接按键盘上的键即可录入，不需要输入按键名；点击 `组合键` 后按住真实组合键，全部松开后自动录入。重复次数、动作间隔、随机抖动、开始倒计时、停止键放在 `高级设置` 里。

创建模板：

```powershell
py -3 scripts\macro_runner.py init macros\my_macro.json
```

校验动作清单：

```powershell
py -3 scripts\macro_runner.py validate macros\my_macro.json
```

不实际操作桌面的预演：

```powershell
py -3 scripts\macro_runner.py play macros\my_macro.json --dry-run
```

实际运行：

```powershell
py -3 scripts\macro_runner.py play macros\my_macro.json
```

`write` 动作遇到中文等非 ASCII 文本时会使用剪贴板粘贴，因此依赖里包含 `pyperclip`。

录制点击和按键，按 `Esc` 可提前停止：

```powershell
py -3 scripts\macro_runner.py record macros\recorded.json --duration 10
```

## 手动追加动作

```powershell
py -3 scripts\macro_runner.py add-click macros\my_macro.json --x 100 --y 200 --button left
py -3 scripts\macro_runner.py add-press macros\my_macro.json --key enter
py -3 scripts\macro_runner.py add-hotkey macros\my_macro.json --keys ctrl s
py -3 scripts\macro_runner.py add-write macros\my_macro.json --text "hello"
py -3 scripts\macro_runner.py add-write macros\my_macro.json --choice "本地测试A" --choice "本地测试B"
py -3 scripts\macro_runner.py add-wait macros\my_macro.json --seconds 1.5
```

## 配置字段

- `interval_seconds`: 每个动作后等待的基础间隔。
- `jitter_seconds`: 在基础间隔上做正负随机抖动，最终不会小于 0。
- `repeat_count`: 重复运行次数。
- `countdown_seconds`: 开始前倒计时，方便切到目标窗口。
- `safe_stop_key`: 安全停止键，默认 `esc`。同时支持 `Ctrl+C`，并保留 `pyautogui` 的屏幕角落 fail-safe。
