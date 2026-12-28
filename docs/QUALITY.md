# 安全与质量检查使用指南

新命令可直接在受信任的 Git 项目根目录运行，无需启动模型或配置账户。
在仓库外使用时先安装本工具。开发环境建议用专用虚拟环境。

```bash
python -m pip install -e '.[quality,test,dashboard]'
aicov scan
aicov scan --base origin/main
aicov report --list
aicov dash
```

未配置 aicoverage.toml 时，以上质量检查使用当前目录。已有项目可通过全局
`--config` 指定配置。不要对来源不明的配置执行旧的 build、loop 或 mr 命令。
宿主机构建仅接受单条命令和带引号的参数，不提供 shell 变量展开、管道或重定向。
复合操作请移入经审查的构建脚本。构建程序及 Makefile 本身仍须可信。
启用沙箱后，运行时缺失或指定 host 均停止任务。
新增 security 和 load 不调用这条路径。

## 如何读结果

| 返回码 | 含义 | 处理 |
| --- | --- | --- |
| 0 | 所有选中的必需步骤成功执行 | 继续查看观察项计数。静态告警仍需复核。 |
| 1 | 检测命中阻断条件 | 查看检查名及原因，修复后复测 |
| 2 | 工具、样本、能力或证据不足 | 先恢复检查条件，再重跑 |
| 3 | 所有可选检查均显式关闭 | 不得当作通过 |

一个任务一份 `.aicoverage/runs/Q_*/` 本地记录。quality_summary.json 为版本化摘要，
provenance.json 在本地记录可用的 Git 版本、工具版本、镜像 ID 和用时，report.md 供人阅读，events.jsonl 逐项记录。执行 `aicov report Q_…` 查看指定摘要。
只读看板只允许绑定本机。旧版运行报告可能含路径和上下文，不要公开代理看板。
现有 MR 命令可加 `--quality-run Q_…` 引用一次独立结果，使用前请核对提交版本。
关联不会重跑检查、证明结果属于当前提交或改变原有覆盖率结论。

## 代码与证据

- 全量检查 Git 已跟踪 Python 文件的当前内容。增量模式还需基线为 HEAD 祖先，
  检查基线到当前工作树的变更文件和基线到 HEAD 的提交历史。增量没有适用 Python
  文件返回未完成，历史检查仍独立进行。仅新增但未纳入 Git 的文件不在范围内。
- Bandit 以观察模式运行。bandit.json 只保留规则、位置和严重度，不能据此断定漏洞。
  发布前单独执行 `python scripts/check_history.py origin/main HEAD`。此检查逐提交扫描新增文本，
  工具或历史缺失时停止。它属于启发式检测，不能代替人工复核或服务端分支保护。
- C/C++ 诊断适配器接受规范化的 JSON。使用
  `aicov scan --diagnostics examples/quality-diagnostics.json`，可加 `--previous` 指定旧文件。
  顶层 context 表示编译器、目标、规则版本和范围的联合标识。环境改变或同一签名重复时不可比。
  旧记录消失记 unverified，不自动宣布已修复。计数见 diagnostics.json。
- 可选的依赖检查通过 `--audit REPORT --lock LOCK --approved-sha256 DIGEST` 同时给出。
  DIGEST 必须来自独立可信的审核记录。仅接受预审证据，不在线请求漏洞库，不自行证明发行人身份。
  报告 JSON 字段为整数 version=1、issuer 字符串 reviewed-offline、整数 Unix 时间 issued 与 expires
  （有效期至多 7 天，左闭右开）、lock_sha256、整数 packages、covered、findings。
  报告需覆盖清单内全部依赖。清单完整性和实际公告检查由上游审核方负责，摘要不匹配或已过期返回 2。

## 隔离验证

需要 Linux 容器、cgroup v2 及可用的资源限制。只使用从本工作分支审核后构建的镜像。
用完整 ID 选定本地镜像，运行时不拉取。首次构建需要可用的 Python 基础镜像。

```bash
docker build -f docker/quality.Dockerfile -t aicov-quality:local .
image_id=$(docker image inspect -f '{{.Id}}' aicov-quality:local)
aicov security --image-id "$image_id"
aicov load --image-id "$image_id"
aicov load --profile staged --image-id "$image_id"
```

安全回归检查合成路径边界、角色报告文件名及摘要字段过滤，并检查容器能力。
不代表真实业务系统通过渗透测试。看板 API 的只读与异常输入测试由 pytest 运行。

负载只面向容器内自行启动的固定回环服务，不接受目标参数。冒烟 1 用户，15 秒，
最多每秒 2 次，首错停止。手动分级依次为 1、3、5 用户，每档 30 秒，
全局最多每秒调度 10 次，总量不超过 900。每档只统计最近 10 秒完成样本，
至少 20 个且错误率严格超过 5% 时停止。连续 3 次超时也停止。未满足采样要求记未完成。
load.json 按档记录实际请求、错误、超时、耗时、吞吐和延迟分位数（微秒），
样本不足 100 时省略 p99。数据反映隔离样例的运行状况，不推断生产容量。
比较时按相同镜像及资源配置分别跑三次，取各档中位数，仅作观察。

## 变更记录与回滚

参阅 [方案](PLAN_security_quality.md)、[变更记录](../CHANGELOG.md) 和 Git 提交正文。
本阶段保留每次修订，不压缩历史。回滚时按逆序使用 git revert，并重新执行测试。
自动化检查仅申请只读仓库权限，不负责批准或合并。

本轮回归数据和兼容性变更参阅[安全修复与验收记录](SECURITY_VERIFICATION.md)。
