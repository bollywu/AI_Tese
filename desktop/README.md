# AI_Tese 质量助手 · Windows 试用版

这是 Windows x64 桌面客户端。预检对象是 AI_Tese 仓库自身。WSL 执行已安装的 Python 包，窗口经标准输出读取 JSON 行，未启动额外网络服务。运行项目测试会执行当前检出代码，只对受信任的分支使用。桌面入口不执行模型生成的命令，不修改仓库、不推送和合并。

## 使用

1. 启动本机生成的 AI_Tese_Studio.exe，核对项目与 WSL 发行版，点击“开始预检”。如果当前工作区不干净，先核对文件并整理变更，无需为运行检查而盲目提交。
2. 依次确认工作区、提交历史、已跟踪 Python 文件的全量静态扫描和 pytest。默认基线为本地 origin/main 与 HEAD 的共同祖先。两者共同祖先为 HEAD 时比较第一父提交。这是本地快照，检查前按需更新本地远端引用。缺少可用基线或结果时不判通过。
3. “阻断”优先于“待补证”。已知测试失败、历史命中或中高危静态提示阻断。测试少于基线 194 项、跳过、缺少报告、测试期间版本或工作树变化等需补证。低危提示保留。通过只表示本地四项满足试用策略。基线数量来自 47bb7b9，不能代替用例身份清单或业务验收。
4. 运行结果在 WSL 项目下的 `.aicoverage/gates/G_*/result.json`，逐条扫描位置在同目录的 `bandit.json`。Windows 端在 `%LOCALAPPDATA%\AI_Tese\Studio\runs` 保存摘要和可选解读。左边显示最近 12 份，旧记录保留在磁盘，点击“导出报告”保存规则结论为 Markdown。历史结果只供回看。
5. 可选的“DeepSeek 解读”在确认预览后调用本机工作台的 review.py 只读入口，每份报告仅派一次，可能消耗现有模型额度。提示仅用预定义中文模板、状态枚举和校验后的数字组装，不发 Git 信息、路径、用例名或日志。保存成功后可从历史回看。模型返回内容只作文本展示，导出报告只含本地判定。未安装时可独立运行四项检查。

## 重新构建

Windows 需具备 .NET Framework 4.8、64 位 C# 编译器和 WPF。WSL 使用 Ubuntu，预先安装 Git、GCC/gcov、Node、CodeGraph 及本项目的依赖。目录请输入只含字母、数字、下划线、连字符、点及斜杠的绝对 Linux 路径。安装示例供新环境使用，已配置环境直接运行。

```bash
# 在 WSL 的此分支仓库根执行
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[test,quality,dashboard]' httpx2
npm install --prefix .venv/codegraph-tools --no-audit --no-fund @colbymchenry/codegraph@1.6.7
ln -s ../codegraph-tools/node_modules/.bin/codegraph .venv/bin/codegraph
.venv/bin/python -I -m aicoverage.gate --stream
```

```powershell
# 在 Windows PowerShell 中从保存 desktop 目录的位置编译
.\desktop\build.ps1 -Root '/home/example/AI_Tese' -Distribution Ubuntu
```

可按需用 -OutputDirectory 指定输出目录。对使用专门协作工作台的用户，可用 -ReviewScript 指向已有 review.py，要求同级存在“工作台”目录和已验证的 DeepSeek Harness 配置。路径在本机构建时嵌入，生成的 exe 不适合直接分发给其他用户。仓库仅保留源代码和构建步骤。

命令行可用 `python -I -m aicoverage.gate --base <祖先提交>` 明确范围。退出码 0 通过、1 阻断、2 待补证。程序使用项目内的独占锁，测试子进程上限 360 秒，桌面启动的 Linux 执行器另设 600 秒总上限。桌面端 `--verify` 可在无窗口自检时实际运行同一组本机测试，在可执行文件同目录覆盖 Studio-check.png 及 Studio-check.md，不调用模型。默认构建未签名，尚无安装器、自动更新和多项目选择。

本地预检不验证远端分支保护、审计证据、业务覆盖率或线上容量。完整路线见[质量门禁与智能体规划](../docs/QUALITY_AGENT_PLAN_zh.md)。
