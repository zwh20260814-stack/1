# Study Log · 学习记录小工具

一个只依赖 Python 标准库的命令行小工具，用来记录每天学了什么、学了多久，并按科目或日期查看统计。

## 功能

- `add`：记录一次学习（时长、科目、日期、可选备注）
- `list`：按日期、起始日期或科目筛选记录
- `stats`：按科目汇总总时长，支持日期区间
- `delete`：按编号删除记录（原子重写数据文件）
- 数据以 JSON Lines 保存，便于查看和备份；输入有校验，损坏的记录会报出具体行号

## 环境要求

- Python 3.10 或更高版本
- 不需要安装任何第三方依赖

## 快速开始

在仓库目录运行：

```powershell
python study_log.py add 25 "高等数学" --note "极限与连续"
python study_log.py add 40 English --date 2026-12-27 --note "reading"
python study_log.py list
python study_log.py list --subject "数学"
python study_log.py stats
python study_log.py delete 2
```

默认数据文件为 `~/.study-log/sessions.jsonl`。可以用全局参数 `--file PATH` 或环境变量 `STUDY_LOG_FILE` 指向别的位置（`--file` 优先）：

```powershell
python study_log.py --file .\sessions.jsonl add 30 Math
$env:STUDY_LOG_FILE = "D:\notes\sessions.jsonl"
python study_log.py stats
```

## 命令参考

| 命令 | 说明 |
| --- | --- |
| `add MINUTES SUBJECT [--date YYYY-MM-DD] [--note TEXT]` | 新增一次学习记录；时长范围 1–1440 分钟，日期默认今天且不能是未来 |
| `list [--date YYYY-MM-DD \| --since YYYY-MM-DD] [--subject SUBJECT]` | 列出记录，按日期和编号排序；`--date` 与 `--since` 互斥 |
| `stats [--since YYYY-MM-DD] [--until YYYY-MM-DD]` | 显示记录数、总分钟数、活跃天数、按科目汇总 |
| `delete ID` | 删除指定编号的记录；找不到时返回退出码 1 |
| `--file PATH` | 全局参数，需写在子命令之前 |

退出码：`0` 成功；`1` 删除时编号不存在；`2` 输入或数据文件错误。

## 数据格式

每行一个 JSON 对象：

```json
{"id": 1, "date": "2026-12-28", "minutes": 25, "subject": "高等数学", "note": "极限与连续"}
```

## 运行测试

```powershell
python -m unittest -v
```

## 项目结构

| 文件 | 内容 |
| --- | --- |
| `study_log.py` | 全部业务逻辑与命令行入口 |
| `test_study_log.py` | 单元测试与命令行往返测试 |
| `README.md` | 使用说明 |

## 许可

[MIT License](LICENSE)
