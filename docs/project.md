# 项目接续

项目包把计划、当前问题和一份经核对的证据快照嵌入 Python ZIP。主控运行一次 `resume` 即可读取基准数据和本机近期讨论。此路径不需要常驻服务。正式工单和外部操作由[宿主运行时](runtime.md)单独处理。

## 准备项目包

在受控目录中准备 UTF-8 编码的 `project.json`。下例只使用虚构的文档检索任务。外层 `project` 必须与目标目录名一致，`task` 必须引用一个具有 `comparison` 的核验任务。普通任务计划不能直接替代这份项目配置。

```json
{
  "project": "catalog",
  "task": "compare",
  "focus": "检查同义词对首条检索结果的影响",
  "evidence": {"sample": "synthetic"},
  "plan": {
    "goal": "改进文档检索",
    "question": "加入同义词后，首条结果是否变化？",
    "scope": "仅讨论合成样例",
    "hypotheses": {"ranking": "同义词能改变首条结果"},
    "definitions": {
      "keyword": {"meaning": "关键词匹配", "availability": "online", "source": "检索接口"},
      "review": {"meaning": "事后人工复核", "availability": "offline", "source": "审核表"}
    },
    "tasks": [{
      "id": "compare",
      "kind": "probe",
      "title": "对比首条结果",
      "hypothesis": "ranking",
      "expected": "相同查询输入下首条结果变化的次数",
      "requires": [],
      "workers": ["reviewer"],
      "checks": {"changed": ["gt", 0]},
      "comparison": {"field": "baseline", "candidates": ["keyword", "review"]},
      "if_held": "哪些查询实际触发了同义词匹配？"
    }]
  }
}
```

以下命令从源码根目录执行，假设仓库的上级目录已有 `private/project.json` 和待绑定的 `private/catalog/`。Python 3.9 及以上可用，Windows 可把 `python` 换成 `py -3`，macOS 可换成 `python3`。输出文件名须未被占用。

```sh
python -B -m examples.bundle ../private/project.json ../private/catalog.zip
cd ../private/catalog
python -I -S -B ../catalog.zip activate .
```

包内的 `project.json` 为明文，包本身可执行。只分发给获准访问该项目的人，并在执行前核对来源。激活时创建 `.zstack/`、忽略规则、`v10.pyz`、状态库和项目设置。激活程序在 `AGENTS.md` 和 `GEMINI.md` 末尾追加有边界标记的指引，保留现有内容。发现其他版本的状态目录时拒绝覆盖。独立运行时安装不会升级已经嵌入的项目包。

## 验证入口

在目标根目录运行。下例中的任务和方法名称来自上面的配置。

```sh
python -B .zstack/v10.pyz doctor
python -B .zstack/v10.pyz resume
python -B .zstack/v10.pyz brief compare
python -B .zstack/v10.pyz check keyword
python -B .zstack/v10.pyz check review
```

- `doctor` 显示版本、入口标记、方法资格和讨论记录的读取状态。能读取讨论库不代表已经存在有效交接。
- `resume` 返回项目重点、当前任务、证据和讨论记录。`brief` 可以选择另一核验任务。
- `check keyword` 应返回 0，`check review` 应返回 2。检查仅判断方法能否作为在线对照，不授予执行权限。
- 方法的 `availability` 可取 `online`、`offline`、`unknown`。只有候选集合中标为 `online` 的方法合格。报告与独立核验中的对照字段必须一致，其他判据仍需满足。来源和分类的真实性由项目负责人核对。

## 如何接续讨论

安装后在同一 T3 环境和同一工作区新开主线程。主控按项目指引读取状态。程序从当前用户的 `~/.t3/userdata/statev2.sqlite` 只读查询匹配工作区的记录，限激活后创建、未删除、未分叉的线程，且只读取成功轮次里已经完成的公开助手消息。

当判断、有效反证或下一问题发生变化时，按 `resume` 返回的 `protocol` 在公开答复中单独写一行 `ZSTACK/3`。记录包含四个字段。

| 字段 | 含义 |
| --- | --- |
| `base` | 使用当前 `journal.cursor` |
| `finding` | 新判断及其依据 |
| `next` | 待解决的问题 |
| `method` | 推荐的在线对照 ID，无推荐时留空字符串 |

程序按完成顺序重建记录。游标匹配、字段完整且方法合法时，记录才会推进游标。结果保留最近五条有效记录和最近五条错误。记录仅供讨论，不能替代核验或改变授权。遗漏记录、错误归因和未调用入口仍有可能。

出现 `journal.unavailable` 时，基准数据仍可使用，但近期讨论未经核实。删除早期线程、回滚历史或修改 T3 表结构都可能中断后续交接。切换客户端设备时应继续访问原来的 T3 环境和项目。各台主机的讨论记录互相独立，不要同步正在使用的数据库。

## 撤回项目绑定

先确认没有活动作业。只移除两个入口文件中由 `<!-- zstack:project:v10 -->` 和 `<!-- /zstack:project:v10 -->` 标记的块，将项目的 `.zstack/` 移到受控归档位置。保留原有项目规则和未提交修改。撤回前应单独保存仍需保留的有效判断，项目包本身不含完整 T3 讨论历史。
