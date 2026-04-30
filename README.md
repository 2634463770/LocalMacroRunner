# LocalMacroRunner

一个本地 Windows 鼠标键盘宏录制器，界面参考常见鼠标宏软件的工作流：

1. 新建宏
2. 开始录制
3. 在目标软件里操作鼠标和键盘
4. 停止录制
5. 预演
6. 播放

## 下载使用

普通用户不需要安装 Python。到 GitHub Releases 下载：

```text
LocalMacroRunner.exe
```

双击打开即可。

## 功能

- 录制鼠标点击和键盘按键
- 手动添加按键、组合键、输入文本、等待
- 点击 `按键` 后直接按键盘上的键即可录入，不需要输入按键名
- 动作列表可上移、下移、删除、清空
- 支持重复次数、动作间隔、随机抖动、开始倒计时
- 支持安全停止键，默认 `Esc`
- 随机抖动只用于本地软件响应容错、等待窗口加载、避免固定时间造成操作冲突

## 从源码运行

```powershell
py -3 -m pip install -r requirements-macro.txt
py -3 scripts\macro_launcher.py
```

## 重新打包 exe

```powershell
powershell -ExecutionPolicy Bypass -File .\build_macro_exe.ps1
```

生成文件：

```text
dist\LocalMacroRunner.exe
```

## 验证

```powershell
py -3 -m unittest tests.test_macro_runner
py -3 scripts\macro_runner.py validate macros\example_macro.json
```

## 安全边界

本工具只用于你有权限操作的本地软件自动化。不要用于绕过平台检测、反作弊、风控、验证码或任何未授权系统。
