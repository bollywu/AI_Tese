# 三业务质量试点验收

2026-12-29 · 优先港口管理 · 所有业务改动保留在独立质量分支

本轮把三套现有业务作为试点，先确认实际技术栈与工作树，再修复可复现的问题、补回归、验证报告和配置 CI。没有连接生产数据库、请求外部业务目标或执行生产部署。以下结果是本轮选定范围，不能代替全部业务发布验收。

## 优先完成的港口管理系统

[质量分支](https://github.com/bollywu/port_manage/tree/quality/business-regression)包含三笔提交，依次为 b08fdd9、ba78c7b 和 644f438。[云端 CI](https://github.com/bollywu/port_manage/actions/runs/52457761084)的两组 Go 检查及 port-quality 汇总均通过。默认 master 未改。

修复公开注册接受 admin、manager 和无效角色，普通用户读写其他用户资料、自身修改 role/active，以及 viewer 修改船舶的权限问题。管理员正常管理和本人普通资料修改保留。公开注册仍兼容 viewer/operator，独立核对当前路由后确认两者都没有船舶、泊位、货物写权限。今后增加 operator 权限时必须同步复核注册策略。

泊位分配增加现有泊位引用检查，并用条件更新和 RowsAffected 核对船舶及泊位状态。新增回归验证第二次写入失败、两种条件更新失配时的数据库回滚，避免只更新一半。

| 检查 | 实测结果 |
| --- | --- |
| 原始本机基线 | 63 个 Go 测试事件通过 |
| 修复后本机完整回归 | 82 个测试事件通过，0 用例跳过 |
| 本机 race 与 go vet | 通过 |
| 云端 Go 1.22.2 | 82 事件通过，0 用例跳过，覆盖率 52.2% |
| 云端 stable 实际 Go 1.27.5 | 82 事件通过，0 用例跳过，覆盖率 36.3% |
| 无测试事件包 | 7 个，单列，不当作业务已覆盖 |

测试事件包括父测试和子测试。新增的 19 个事件不等于 19 个独立缺陷。修复前定向回归有 11 个失败事件，包含父级，用于证明原实现存在越权或状态一致性问题。两工具链的覆盖率原始统计不同，尚未逐文件对账，不跨版本比较回退。

可重复执行入口是 `bash scripts/quality-check.sh`。它校验 Go 模块、运行 vet、race、覆盖统计，并确认六组新增的关键授权及事务回归仍然存在。Go JSON 报告、覆盖率与验收说明参见该分支的 `docs/QUALITY_BUSINESS.md`。原有 aicoverage.toml 修改及船舶轨迹方案完整保留，未混入提交。

本轮使用隔离的 SQLite 内存库和 httptest。Go race 不证明 MySQL 事务竞争正确。下一步优先补 MySQL 同泊位并发分配、死锁重试、JWT 角色撤销即时生效与生产工具链及依赖审计。

## 外卖年度账单

实际技术栈是 Java 17、Spring Boot、Maven、H2 合成测试及本机 Redis，没有按前端工程处理。[质量分支](https://github.com/bollywu/waimai/tree/quality/business-validation)包含 b7c716f 业务修复、4332b21 CI 记录及 269a43d 测试隔离修复。默认分支未改。

修复三项可复现问题。

- 分享参数原先按 UTF-16 字符逐个生成百分号编码，中文与 emoji 无法正确还原。现在使用 UTF-8 编码并正确处理空格。
- 合并并发请求的加载函数抛出 Error 时，没有完成共享 future，跟随请求可能长期等待。现在通知等待方，并保证后续可重试。
- 嵌入式 Redis 启动探测没有连接超时。现在限定探测时间，避免 CI 启动长期挂住。

新增回归在原始实现的临时副本中运行 5 项，3 项失败。最终本机 `clean verify` 完成 38 项测试，0 失败、0 错误、0 跳过，产生 10 份 Surefire XML、JaCoCo 和可执行 jar。JaCoCo 行覆盖率为 883/1036，即 85.23%，分支为 201/1004，即 20.02%，方法为 324/398，即 81.41%。分支覆盖较低，下一步应补异常路径、消息重试、额度竞争与账单边界。

WSL 原先缺少 JDK 17。本轮从已签名的软件源取得隔离工具链，临时目录中安装 JDK、下载 Maven 依赖，没有改全局 Java 环境。本机脚本为 `bash scripts/verify-business.sh`，需要 Java 17、Maven 和 redis-server。脚本拒绝复用 6390 上现有的服务，避免测试清理碰到其他实例。最终 JUnit 检查要求至少 38 项且没有失败、错误或跳过。

云端入口为 .github/workflows/business-quality.yml。首次云端运行 52458390451 拦下 3 个失败，主控没有将本机通过替代云端结论。按相同类顺序本地复现后，确认固定 ACT_TEST 活动导致幂等记录共享。再做正序完整复验时，固定 H2 库使不同 Spring 上下文的调度器抢先消费消息。269a43d 将活动和请求按用例隔离、H2 按上下文隔离，保留全部原断言，并新增跨活动幂等回归。

最终 alphabetical 与 reversealphabetical 两种顺序的统一脚本各执行 38 项，均零失败、错误、跳过。主控再次用原生证据校验器导入 10 份最终 XML。[最终云端 CI](https://github.com/bollywu/waimai/actions/runs/52459740301)在 269a43d 上成功，保留首次失败作为门禁有效拦截和顺序污染的证据。生产数据源、调度器和业务期望没有因测试隔离而改变。行、分支及方法覆盖率与初次本机结果一致。

## ModSecurity

本地分支 quality/local-api-regression-20261229，提交 ee82ccfe。新增文件全部位于 quality_checks，没有改上游核心。其 origin 指向 OWASP 官方仓库，因此本轮没有向上游推送。独立提交可在本机审阅，另提供补丁保存。

| 范围 | 实测结果 |
| --- | --- |
| 新增离线 C API 回归 | 13 项通过，0 失败、错误、跳过 |
| 选定原生策略文件 | 3 个文件内部共 12 项通过，0 跳过、禁用 |
| 缺少库、复用证据目录 | 负向守卫拒绝通过 |

测试覆盖合成请求允放与拒绝、空和重复参数、大小写及编码边界、事务隔离、DetectionOnly、Off 和明确的规则语法错误。不启动外部目标服务。运行器设置超时，并将工作目录和 GCOV_PREFIX 重定向到新目录。

C API 的 JUnit 有 13 项。原生 JUnit 有 3 个文件级包装用例，内部真实计数是 12，不能把 3 和 12 相加。首轮曾误认为未知 @操作符必须报错，核对现有语法后没有据此修改引擎，改用无歧义的负向样例。

复用的动态库和原生程序来自已有构建，记录了动态库摘要，尚未验证当前源码的干净重建。部分默认 unit 资源缺失，没有把零样本当作全量成功。用户已有 tests、aicoverage.toml、.gitignore 和子模块改动全部保留。

可重复命令如下，需要已构建产物，输出目录须全新。

```bash
python3 -I quality_checks/run.py --output /tmp/modsecurity-api-new
python3 -I quality_checks/run_native.py --output /tmp/modsecurity-native-new
```

## AI_Tese 如何接收这些结果

新增 `python -m aicoverage.business_evidence`，接受原生 JUnit 或 Go JSON，不套用工具自身的 194 项基线。失败阻断，空样本、跳过、计数矛盾、重复标识、截断流、缺少报告和异常退出不能得到通过。18 项新增校验回归通过，AI_Tese 全部测试当前为 237 项通过。

先在 AI_Tese 环境中激活虚拟环境。以下为本轮已有报告的本机复核示例，报告路径仅在此次验证机器有效。

```bash
python -I -m aicoverage.business_evidence --format go-json \
  --report /tmp/port-quality-tests.jsonl --exit-code 0
python -I -m aicoverage.business_evidence --format junit \
  --report /tmp/modsecurity-quality-api-verified-20261229/junit.xml --exit-code 0
```

多份 Surefire 报告通过重复 --report 参数传入。--exit-code 必须是原测试命令的真实状态，不能为了通过手工填 0。此次示例原命令均已验证为 0。CI 每次先运行原生测试，保留真实退出码，再导入该次新报告。原生测试已经失败时，应保持失败，不能让后续摘要覆盖。

本轮主控已实际导入港口普通及 race 两份 JSON、ModSecurity 两份 JUnit，以及外卖 10 份 Surefire 报告，全部满足各自供给证据的计数和结果一致性。摘要明确标为 supplied reports only，不能证明报告的新鲜度、源码与提交绑定、完整业务范围或生产可发布。主控另行核对分支、工作树及报告产生过程，干净检出中的云端 CI 作为独立复验。

桌面质量助手当前仍以 AI_Tese 自身为预检对象，没有将这三套业务冒充为已经支持的一键多项目 App。先验证原生测试入口及报告契约，再将项目选择、命令计划和报告路径接入桌面任务模型。生产部署与分支保护设置本轮没有改变。

## 证据与变更记录

港口与外卖分支均保留每笔提交和专门变更记录。ModSecurity 保留独立本地提交与补丁，等待有写权限的用户 fork。临时工具链和报告位于 /tmp，可能被系统清理，重要结果应复制到用户自己的证据存储。发布前应重新执行，不以临时报告替代最新验证。
