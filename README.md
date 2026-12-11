# Codex 换模型 / 换 provider 实操手册

> 把 Codex（OpenAI Codex 桌面端 + CLI）从一家 API 供应商切到另一家，改完 `config.toml` 却仍然报错？
> 这份手册记录了 2026-12 在真实环境里踩过的全部坑，以及可复用的诊断与修复脚本。

## 适用场景

- 把 Codex 指向第三方 OpenAI-Responses 兼容服务（自建网关、聚合中转、官方 API）
- 在同一台机器上反复切换模型 / 供应商
- 症状：改了 `model` 却报 `model not supported`、`No available channel for model ...`、`503`
- 症状：续用旧会话报 `No tool output found for tool call ...`

## TL;DR

```bash
# 1) 确认你改的是"哪一个" config（本机可能有三个）
echo $CODEX_HOME
# 2) 改完 config，务必在"真实工作目录"下验证，别在 /tmp 验证
cd <你的会话工作目录> && codex exec --skip-git-repo-check "reply OK"
# 3) 同步会话历史里的模型名（否则压缩步骤仍发旧模型）
python scripts/migrate_session_model.py <新模型名>
# 4) 重启桌面端（会话文件被独占，改动不重启不生效）
```

## 一、先搞清楚：Codex 有三层配置

| 层级 | 路径 | 说明 |
|---|---|---|
| 环境变量 | `$CODEX_HOME` | **最高优先级**。设了它，`~/.codex` 就完全不是配置目录 |
| 用户级 | `$CODEX_HOME/config.toml` | 主配置：`model` / `model_provider` / `model_catalog_json` |
| 项目级 | `<cwd>/.codex/config.toml` | **会被读取**，且部分键生效 |

项目级配置的行为很容易误判，实测结论（Codex 0.174）：

- **生效**：`model`、`model_reasoning_effort`、`model_catalog_json` 等
- **被忽略**（会打印 warning）：`model_provider`、`model_providers`、`notify`

于是最典型的翻车组合出现了：

```
model          = "model-A"        # 来自项目级配置
base_url/token = "https://provider-B"   # 来自用户级配置（项目级的 provider 段被忽略）
→ 拿 A 的模型名打 B 的网关 → 503 / model not supported
```

**判定方法**：把会话工作目录放进 `codex exec`，看输出头部的 `model:`，那才是真正生效的值。

> 忠告：不要把 Codex 的工作目录设在 `$HOME` 根目录。那样 `$HOME/.codex` 会同时扮演"配置目录"和"项目级配置"，两边不一致就必然混搭。

## 二、关键：模型名不止存在 config 里

改 `config.toml` 只影响**新会话**。Codex 在会话状态里保存了多份模型副本，续用旧会话时它们会覆盖你的配置：

| 位置 | 作用 | 是否影响请求 |
|---|---|---|
| `rollout-*.jsonl` 的 `turn_context.payload.model` | 每轮上下文 | 采样请求 |
| `world_state.payload.state.model` | 恢复会话时的世界状态 | 恢复后的模型 |
| `world_state.payload.state.collaboration_mode.model` | 协作模式内嵌模型 | 同上 |
| `thread_settings_applied.thread_settings.model` | 线程设置快照 | 界面显示的模型 |
| `token_usage_record.payload.model` | 用量记录 | **预采样压缩**用它决定发什么模型 |
| `compacted.payload.resume_metadata.previous_turn_settings.model` | 上次压缩时的设置 | **预采样压缩** |

最容易漏的是最后两行。表现非常有迷惑性：

> 头部显示 `model: gpt-6.1-terra`，日志里 `run_pre_sampling_compact` 却发 `model=deepseek-flash`。

因为**续用大历史会话时会先跑一次压缩**，压缩的模型取自会话状态，而不是 config。

### 诊断：直接看日志

```python
import sqlite3
con = sqlite3.connect('file:' + CODEX_HOME + '/logs_2.sqlite?mode=ro', uri=True)
for ts, lvl, target, body in con.execute(
    "select ts, level, target, feedback_log_body from logs "
    "where feedback_log_body like '%run_auto_compact%' order by id desc limit 20"):
    print(ts, lvl, target, body[:300])
```

如果看到 `run_auto_compact{...}:model_client.stream_responses_api{model=<旧模型>}`，就是本文档说的问题。

### 修复

```bash
# 先退出桌面端（否则会话文件被独占，写入会 PermissionError）
python scripts/migrate_session_model.py <新模型名>          # 未归档会话
python scripts/migrate_session_model.py <新模型名> --all    # 含归档
python scripts/migrate_session_model.py <新模型名> --dry    # 只统计不改
```

脚本只替换 **key 恰好为 `model`** 的结构化字段，正文里出现的模型名（对话内容）不会被动。

## 三、第二个坑：`No tool output found for tool call ...`

与换模型无关，但会在换 provider 后暴露——旧的中转往往宽容，严格的官方 API 会拒。

**成因**：桌面端把跟进消息设为 `steer`（默认值）时，你可以在工具执行中途插话，该轮被 abort，工具输出被记录到用户消息**之后**：

```
function_call(call_X)  →  user message  →  function_call_output(call_X)
```

严格实现（如 DeepSeek 官方 API）会判为"这个调用没有输出"。特征是**该轮 300ms 左右秒失败**，且每次续轮都复现。

**修复**：把落在用户消息之后的输出前移到该消息之前。

```bash
python scripts/fix_tool_order.py --all        # 只检查（运行中也可跑）
python scripts/fix_tool_order.py --all --fix  # 需先退出桌面端
```

**根治**：把 `followUpQueueMode` 设为 `queue`（跟进消息排队，等当前轮结束），代价是不能中途纠偏。该键取值只有 `queue / steer / interrupt`，桌面版默认 `steer`。

## 四、必须遵守的操作顺序

会话 `rollout-*.jsonl` 在桌面端打开该会话时被独占，`os.replace` 会抛 `PermissionError`（原文件安全，不会损坏）。所以：

```
停桌面端  →  改文件  →  校验 JSONL  →  重启桌面端
```

Windows 上停止/启动：

```powershell
Stop-Process -Name ChatGPT -Force
Stop-Process -Name codex  -Force
explorer.exe shell:AppsFolder\<AUMID>     # AUMID 见 Get-AppxPackage 清单
```

`scripts/fix_and_restart.py` 把这个循环封装成一条命令（Windows 专用，AUMID 需按你的安装修改）。

## 五、验证清单（别只看文件内容）

1. **端点层**：`GET /models` 里真有你要的模型名；`POST /responses` 返回 200
2. **解析层**：在**真实工作目录**下 `codex exec`，头部 `model:` 是预期值
3. **工具层**：让模型执行 `echo OK`，确认 tool call 能跑通（agent 场景必须测）
4. **续用层**：`codex exec resume <session-id> "reply OK"`，应出现 `context compacted` 且无旧模型警告
5. **完整性**：改过的 JSONL 逐行 `json.loads`，0 失败
6. **重启后**：`config.toml` 未被覆盖、无旧 provider 残留

## 六、坑位速查

| 现象 | 真实原因 | 处理 |
|---|---|---|
| 改完 config 没反应 | `$CODEX_HOME` 指向别的目录 | 确认环境变量，改对文件 |
| `model not supported` / 503 但 config 明明是对的 | 项目级 `.codex/config.toml` 的 `model` 覆盖 | 同步项目级 config，或换工作目录 |
| 头部是新模型，压缩仍发旧模型 | 会话状态里的 `token_usage_record` / `previous_turn_settings` | `migrate_session_model.py` |
| 续用旧会话 300ms 秒失败 | 工具调用/输出错序 | `fix_tool_order.py --fix` |
| 写入报 `PermissionError` | 桌面端独占会话文件 | 先退出桌面端 |
| 重启后配置被改回 | 切换器类工具（如 cc-switch）用它自己的模板重写 | 在它的界面里切，或改完后别再用它切 |

## 七、安全

- 脚本不会上传任何数据，全部本地读写。
- `config.toml` 里的 token 是明文。**不要把 `config.toml` 提交进任何仓库**；本仓库的示例一律用占位符。
- 修改历史前先备份：脚本会自动在文件旁生成 `*.bak-*`。

## License

MIT

## 维护与贡献

用途与功能边界见上文；协作、中文提交、验证与发行约定见 [AGENTS.md](AGENTS.md)。依赖更新按月检查 GitHub Actions。请在 PR 中记录真实验证结果和未解决事项。
