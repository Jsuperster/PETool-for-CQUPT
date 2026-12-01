# 体育强鲸

Windows 10/11 64 位桌面应用。在 [GitHub Releases](https://github.com/Jsuperster/PETool-for-CQUPT/releases/latest) 下载带 `Setup` 的安装包，从开始菜单启动「体育强鲸」。带 `Portable` 的文件可直接双击运行。两种版本都内置运行环境、Chromium 和题库。没有安装 Chrome 的电脑可以直接使用，考试浏览器由应用启动。GitHub 按钮会通过系统默认浏览器打开仓库。

1. 输入考试账号和密码，点击 **运行**。
2. 按打开的浏览器页面提示填写验证码并登录。
3. 登录后，应用会从「在线学习」下的「学习园地」进入学生首页，再点击「进入考试」。出现多个入口时，请在浏览器中选择。
4. 填答结束后在浏览器中核对并手动提交，完成后关闭浏览器即可。

考试页面需要校园网或可访问学校内网的连接。桌面应用使用临时浏览器会话，账号和密码仅保留在当前进程内。

Maded by Jsuperster

## 从源码启动和构建

```powershell
python -m pip install -r requirements.txt
python -m playwright install chromium
python app_gui.py
```

安装 PyInstaller 和 Inno Setup 6 后，在项目目录执行 `python build_release.py` 即可重新生成两个发行包。若编译器装在自定义目录，可通过 `--iscc` 指定 `ISCC.exe`。

## 命令行用法

在你**自己的账号 / 线上练习页面**上,按本地题库自动点选答案。

**会做:** 启动→在 VSCode 终端临时输入账号密码→自动填入登录页→检测题目并选择答案→停住→你点提交。
**不会做:** 提交试卷 / 保存或打印你的账号密码 / 上传数据(题库只在本地读)。

> 默认每次都使用全新的浏览器会话并重新输入账号密码，适合每次选择不同人员。密码输入时不显示，退出脚本后即丢弃。

---

## 最简单：直接在 VSCode 中运行

1. 用 VSCode 打开整个 `体育` 文件夹。
2. 打开左侧“运行和调试”（快捷键 `Ctrl+Shift+D`）。
3. 顶部选择 **“体育题库：直接启动”**，按 `F5`。
4. 在下方终端输入本次人员的统一认证码和密码。
5. Chrome 打开后查看图形验证码，再回到终端输入验证码并回车。
6. 登录成功后脚本自动等待题目并选择答案。

脚本可以读取项目中自带的体育题库，也可以读取 Downloads 中的题库。
首次尝试可选择 **“体育题库：安全预演（不点击）”**。

---

## 0. 关于"能不能直接接管我现在这个浏览器"

不能。Python 自动化只能驱动**它自己启动的浏览器**,无法直接操控你桌面上那个普通 Chrome 窗口
(除非那个 Chrome 是专门用调试端口启动的,见文末"高级")。

所以流程是:脚本自己开一个全新浏览器窗口 → 自动填入本次账号密码 → 你查看并输入验证码 → 脚本接手。

---

## 1. 安装依赖(只做一次)

VSCode 终端里,进入本文件夹后:

```bash
pip install -r requirements.txt
python -m playwright install chromium
```

---

## 2. 检查题库能否正确解析(不开浏览器)

```bash
python fill_exam.py "C:\Users\Jsuperster\Downloads\2023体育题库（不完全1025题）.xlsx" --inspect
```

- 题量接近 **1025**、题目和答案都对 → 进第 3 步。
- 若题量为 0 或明显错乱 → 把终端输出 + Excel 第一行表头发我,我调解析。

---

## 3. 抓一次页面结构(校准,不选答案)

```bash
python fill_exam.py "C:\Users\Jsuperster\Downloads\2023体育题库（不完全1025题）.xlsx" --dump
```

输入本次登录信息 → 脚本开浏览器并登录 → 自动检测到题目后抓取结构,保存
`page_dump.json` / `page_dump.html` 并打印前几题。

把 `page_dump.json` 发我(或自己看题干/选项是否抓对),确认匹配可靠后再正式跑。

抓取完成后，可直接做一次离线校验（不开浏览器、不点击）：

```bash
python fill_exam.py "C:\Users\Jsuperster\Downloads\2023体育题库（不完全1025题）.xlsx" --check-dump
```

看到“全部题目都能匹配并定位到答案选项”后再正式运行更稳妥。

---

## 4. 正式自动选答

```bash
python fill_exam.py "C:\Users\Jsuperster\Downloads\2023体育题库（不完全1025题）.xlsx"
```

- 终端输入本次人员的账号密码 → 浏览器中查看验证码并在终端输入 → **登录后自动点选**。
- 选完会打印:处理几道、命中题库几道、点击几次、**未命中的题目**。
- 然后在浏览器里核对、**你自己点提交**。
- 提交完,在终端按 **Ctrl+C** 结束脚本(浏览器会一直开着等你)。

常用参数:
- `--slow-mo 500` 放慢过程(默认 300ms)
- `--max 20` 只处理前 20 道,先小范围试跑
- `--wait 600` 等待题目出现的最长秒数(默认 900)
- `--dry-run` 只显示每题拟选答案，不点击任何选项
- `--reuse-login` 不再询问账号密码，改用 `browser_profile/` 中以前保存的登录状态

脚本可以安全重复运行：单选题会设置为正确项；多选题会补上缺少的正确项、清除多余的错误项，
不会因为再次点击而把已经选中的正确答案取消。

---

## 高级:直接操控你自己已登录的 Chrome(可选)

如果不想用脚本自带的浏览器,可以让 Chrome 以调试端口启动,再让脚本连上去(这样登录态就是你现有 Chrome 的):

1. 先完全关闭 Chrome。
2. 用命令行启动(注意给一个独立配置目录,新版 Chrome 才允许调试端口):
   ```bat
   "C:\Program Files\Google\Chrome\Application\chrome.exe" --remote-debugging-port=9222 --user-data-dir="C:\Users\Jsuperster\Desktop\体育\chrome_debug_profile"
   ```
3. 在那个 Chrome 里登录。
4. 运行脚本时加 `--cdp`:
   ```bash
   python fill_exam.py "C:\Users\Jsuperster\Downloads\2023体育题库（不完全1025题）.xlsx" --cdp
   ```

> 注意:独立 `--user-data-dir` 是一个新的浏览器配置,你原 Chrome 的登录不会带过来,需要在这个调试 Chrome 里重新登录一次。

---

## 已知限制

1. 当前脚本按页面中一次加载出来的全部题目处理；若换成**一页一题、必须翻页**的网站，需另加翻页逻辑。
2. 目前自适应支持:radio/checkbox 分组、label 取选项文字、题干去噪、
   答案"字母 / 选项原文 / 对错"三种形态。真实页面若有出入,用 `--dump` 校准。
3. 为避免相似题误答，模糊匹配结果不够明确时脚本会跳过并列入“人工检查”，不会强行选择。
