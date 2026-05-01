# ghostdocs

自动从 Python 函数签名和 docstring 生成专业 API 文档，并直接推送到 GitHub Wiki 或输出到 MkDocs 目录。  
告别手动维护文档，确保文档与代码同步。

## 特性

- 解析 `.py` 文件，提取函数/类的签名、类型注解、docstring 和示例代码
- 生成结构清晰的 Markdown 文档（含参数表格、返回类型、示例代码块）
- 一键推送到 **GitHub Wiki**（通过 Git 自动提交）
- 一键输出到 **MkDocs** 目录（自动生成页面）
- 极简命令行接口，支持批量文件

## 安装

```bash
pip install ghostdocs
```

或者直接从仓库安装：

```bash
pip install git+https://github.com/yourusername/ghostdocs.git
```

## 快速开始

### 1. 文档同步到 GitHub Wiki

```bash
ghostdocs push my_module.py --target wiki --repo owner/repo --token ghp_yourtoken
```

- `--token` 也可以使用环境变量 `GH_TOKEN` 或 `GITHUB_TOKEN`
- 程序会自动 clone 你的 Wiki 仓库，生成 Markdown 页面并推送

> **注意**：请使用具有 `repo` 权限的 [Personal Access Token](https://github.com/settings/tokens)，建议使用最小权限。

### 2. 输出到 MkDocs 目录

```bash
ghostdocs push my_module.py --target mkdocs --output-dir docs
```

`docs/` 目录下会生成 `my_module.md`，可直接被 MkDocs 渲染。

## 命令行参数

```
ghostdocs push <files...> [OPTIONS]
```

| 参数 | 说明 | 默认值 |
|------|------|--------|
| `files` | 一个或多个 `.py` 文件路径 | 必须 |
| `--target` / `-t` | 目标：`wiki` 或 `mkdocs` | `mkdocs` |
| `--repo` | GitHub 仓库，格式 `owner/repo`（wiki 模式必需） | |
| `--token` | GitHub 访问令牌（wiki 模式）；也可通过 `GH_TOKEN` 环境变量传入 | 环境变量 |
| `--output-dir` | MkDocs 输出目录（mkdocs 模式） | `docs` |
| `--branch` | Wiki 仓库分支 | 自动检测 |
| `--message` / `-m` | Git 提交信息（wiki 模式） | `Update documentation` |

## 生成文档示例

假设有以下代码：

```python
# calculator.py
def add(a: int, b: int = 0) -> int:
    """Return the sum of a and b.

    Parameters:
        a (int): The first number.
        b (int): The second number. Default 0.

    Example:
        >>> add(2, 3)
        5
    """
    return a + b
```

生成的 Markdown：

## calculator.add

```python
def add(a: int, b: int = 0) -> int
```

**Parameters**

| Name | Type | Default | Description |
|------|------|---------|-------------|
| `a` | `int` | | The first number. |
| `b` | `int` | `0` | The second number. Default 0. |

**Returns**

`int`

Return the sum of a and b.

**Example**

```python
>>> add(2, 3)
5
```

## 依赖

- Python >= 3.9（标准库用到了 `ast.unparse`）
- Git（仅 wiki 模式需要）

## 开发

```bash
pip install -e .
pytest
```

## License

MIT