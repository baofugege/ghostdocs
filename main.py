```python
#!/usr/bin/env python3
"""
ghostdocs - Automatically generate API docs from Python code and
push to GitHub Wiki or MkDocs directory.
"""

import ast
import argparse
import os
import re
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Union

__version__ = "0.1.0"


# ----------------------------------------------------------------------
# Parsing helpers
# ----------------------------------------------------------------------

def get_docstring(node: ast.AST) -> Optional[str]:
    """Extract and clean the docstring from a function or class node."""
    if (
        isinstance(node, ast.FunctionDef)
        or isinstance(node, ast.AsyncFunctionDef)
        or isinstance(node, ast.ClassDef)
    ):
        if node.body and isinstance(node.body[0], ast.Expr) and isinstance(
            node.body[0].value, (ast.Constant, ast.Str)
        ):
            raw = node.body[0].value.value
            if isinstance(raw, str):
                return textwrap.dedent(raw).strip()
    return None


def extract_example(doc: str) -> Tuple[str, Optional[str]]:
    """Separate the Example section from the docstring.

    Returns (cleaned_docstring, example_code_or_None).
    """
    pattern = re.compile(
        r"(?<=\n|\A)([Ee]xamples?\s*:.*?)(?=\n\S|\Z)", re.DOTALL
    )
    match = pattern.search(doc)
    if not match:
        return doc, None
    example_part = match.group(1).strip()
    # remove the literal "Example:" line and keep the rest as code
    example_lines = example_part.splitlines()
    if example_lines[0].lower().startswith("example"):
        example_lines = example_lines[1:]
    example_code = "\n".join(line.strip() for line in example_lines).strip()
    cleaned = doc[: match.start()].strip()
    return cleaned, example_code


def _param_desc_from_doc(param_name: str, docstring: str) -> str:
    """Try to extract the description for a parameter from a reST/Google style docstring."""
    # Simple pattern: "param_name (type): description" or "param_name: description"
    for pattern in [
        rf"^\s*{re.escape(param_name)}\s*\(.*?\)\s*:\s*(.*?)$",
        rf"^\s*{re.escape(param_name)}\s*:\s*(.*?)$",
    ]:
        m = re.search(pattern, docstring, re.MULTILINE)
        if m:
            return m.group(1).strip()
    return ""


def _build_signature(func: Union[ast.FunctionDef, ast.AsyncFunctionDef]) -> str:
    """Build a human-readable signature line from an AST FunctionDef."""
    args = func.args

    def render_arg(arg: ast.arg):
        annotation = ast.unparse(arg.annotation) if arg.annotation else ""
        return arg.arg + (f": {annotation}" if annotation else "")

    params = []
    # positional-only
    for a in args.posonlyargs:
        params.append(render_arg(a))
    if args.posonlyargs:
        params.append("/")
    # args
    for a in args.args:
        params.append(render_arg(a))
    # vararg
    if args.vararg:
        annotation = ast.unparse(args.vararg.annotation) if args.vararg.annotation else ""
        params.append(
            f"*{args.vararg.arg}" + (f": {annotation}" if annotation else "")
        )
    elif args.kwonlyargs:
        params.append("*")
    # keyword-only
    for a, default in zip(args.kwonlyargs, args.kw_defaults):
        rendered = render_arg(a)
        if default is not None:
            rendered += f" = {ast.unparse(default)}"
        params.append(rendered)
    # kwarg
    if args.kwarg:
        annotation = ast.unparse(args.kwarg.annotation) if args.kwarg.annotation else ""
        params.append(
            f"**{args.kwarg.arg}" + (f": {annotation}" if annotation else "")
        )
    # defaults for non-keyword args
    defaults = args.defaults
    num_defaults = len(defaults)
    if num_defaults:
        for i, d in enumerate(reversed(defaults)):
            idx = len(params) - 1 - i
            # skip any '/' and '*' in params when inserting defaults
            while params[idx] in ("/", "*"):
                idx -= 1
            # add default only if not already present
            if "=" not in params[idx]:
                params[idx] += f" = {ast.unparse(d)}"

    sig = f"({', '.join(p for p in params if p not in ('/', '*') or params.count(p) == 1)})"
    # re-add slash and star properly
    # We'll reconstruct cleanly:
    clean_params = []
    clean_params.extend(render_arg(a) for a in args.posonlyargs)
    if args.posonlyargs:
        clean_params.append("/")
    for a, d in zip(
        args.args,
        args.defaults[len(args.defaults) - len(args.args) :]
        if len(args.defaults) >= len(args.args)
        else args.defaults,
    ):
        s = render_arg(a)
        if d:
            s += f" = {ast.unparse(d)}"
        clean_params.append(s)
    if args.vararg:
        clean_params.append(f"*{render_arg(args.vararg)}" if args.vararg.annotation else f"*{args.vararg.arg}")
    elif args.kwonlyargs:
        clean_params.append("*")
    for a, d in zip(args.kwonlyargs, args.kw_defaults):
        s = render_arg(a)
        if d is not None:
            s += f" = {ast.unparse(d)}"
        clean_params.append(s)
    if args.kwarg:
        clean_params.append(
            f"**{args.kwarg.arg}"
            + (f": {ast.unparse(args.kwarg.annotation)}" if args.kwarg.annotation else "")
        )

    return f"({', '.join(p for p in clean_params if p)})"


def _parse_node(
    node: ast.AST,
    source: str,
    prefix: str = "",
) -> List[Dict]:
    """Recursively extract doc items from a module/class body."""
    items = []
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
            name = f"{prefix}{child.name}"
            doc = get_docstring(child)
            clean_doc, example = extract_example(doc) if doc else ("", None)
            returns = ast.unparse(child.returns) if child.returns else None
            sig = _build_signature(child)

            # parameters info
            params = []
            all_args = (
                list(child.args.posonlyargs)
                + list(child.args.args)
                + list(child.args.kwonlyargs)
            )
            if child.args.vararg:
                all_args.append(child.args.vararg)
            if child.args.kwarg:
                all_args.append(child.args.kwarg)

            for arg in all_args:
                p_type = ast.unparse(arg.annotation) if arg.annotation else "Any"
                default = None
                # find default value
                if arg in child.args.posonlyargs:
                    idx = child.args.posonlyargs.index(arg)
                    offset = len(child.args.args) + len(child.args.posonlyargs) - len(
                        child.args.defaults
                    )
                    if idx >= offset:
                        d = child.args.defaults[idx - offset]
                        default = ast.unparse(d)
                elif arg in child.args.args:
                    idx = child.args.args.index(arg)
                    defaults = child.args.defaults
                    if defaults:
                        num_no_default = len(child.args.args) - len(defaults)
                        if idx >= num_no_default:
                            default = ast.unparse(defaults[idx - num_no_default])
                elif arg in child.args.kwonlyargs:
                    idx = child.args.kwonlyargs.index(arg)
                    if child.args.kw_defaults[idx] is not None:
                        default = ast.unparse(child.args.kw_defaults[idx])

                desc = _param_desc_from_doc(arg.arg, doc or "")
                params.append(
                    {
                        "name": arg.arg,
                        "type": p_type,
                        "default": default,
                        "desc": desc,
                    }
                )

            items.append(
                {
                    "name": name,
                    "kind": "function",
                    "signature": sig,
                    "returns": returns,
                    "doc": clean_doc,
                    "example": example,
                    "params": params,
                }
            )
        elif isinstance(child, ast.ClassDef):
            class_name = child.name
            full_name = f"{prefix}{class_name}"
            class_doc = get_docstring(child)
            clean_doc, _ = extract_example(class_doc) if class_doc else ("", None)
            items.append(
                {
                    "name": full_name,
                    "kind": "class",
                    "doc": clean_doc,
                }
            )
            # recursively extract methods
            items.extend(
                _parse_node(child, source, prefix=f"{full_name}.")
            )
    return items


def parse_module(filepath: Path) -> List[Dict]:
    """Parse a Python file and return list of doc items."""
    source = filepath.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(filepath))
    return _parse_node(tree, source)


# ----------------------------------------------------------------------
# Markdown generation
# ----------------------------------------------------------------------

def generate_markdown(module_name: str, items: List[Dict]) -> str:
    """Generate Markdown documentation for a module."""
    lines = [f"# {module_name}"]
    lines.append("")
    for item in items:
        if item["kind"] == "class":
            lines.append(f"## {item['name']}")
            if item.get("doc"):
                lines.append("")
                lines.append(item["doc"])
            lines.append("")
        else:
            lines.append(f"## {item['name']}")
            lines.append("")
            # signature block
            lines.append("```python")
            sig = f"def {item['name'].rsplit('.', 1)[-1]}{item['signature']}"
            if item.get("returns"):
                sig += f" -> {item['returns']}"
            lines.append(sig)
            lines.append("```")
            lines.append("")

            # Parameters table
            if item["params"]:
                lines.append("**Parameters**")
                lines.append("")
                lines.append(
                    "| Name | Type | Default | Description |"
                )
                lines.append(
                    "|------|------|---------|-------------|"
                )
                for p in item["params"]:
                    dflt = p["default"] if p["default"] else ""
                    desc = p["desc"]
                    lines.append(
                        f"| `{p['name']}` | `{p['type']}` | `{dflt}` | {desc} |"
                    )
                lines.append("")

            if item.get("returns"):
                lines.append("**Returns**")
                lines.append("")
                lines.append(f"`{item['returns']}`")
                lines.append("")

            if item.get("doc"):
                lines.append(item["doc"])
                lines.append("")

            if item.get("example"):
                lines.append("**Example**")
                lines.append("")
                lines.append("```python")
                lines.append(item["example"])
                lines.append("```")
                lines.append("")

    return "\n".join(lines)


# ----------------------------------------------------------------------
# Push targets
# ----------------------------------------------------------------------

def push_to_mkdocs(output_dir: str, pages: Dict[str, str]) -> None:
    """Write generated pages to the MkDocs docs directory."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    for name, content in pages.items():
        (out / f"{name}.md").write_text(content, encoding="utf-8")
        print(f"✓ Written {out / name}.md")


def push_to_wiki(
    repo: str,
    token: str,
    pages: Dict[str, str],
    branch: Optional[str],
    message: str,
) -> None:
    """Clone (or update) the GitHub wiki repo and push documentation pages."""
    wiki_url = f"https://x-access-token:{token}@github.com/{repo}.wiki.git"
    work_dir = Path.cwd() / ".ghostdocs_wiki"

    if not work_dir.exists():
        subprocess.run(
            ["git", "clone", "--quiet", wiki_url, str(work_dir)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    else:
        # pull latest changes
        subprocess.run(
            ["git", "-C", str(work_dir), "pull", "--quiet"],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    # determine branch if not given
    if not branch:
        res = subprocess.run(
            ["git", "-C", str(work_dir), "rev-parse", "--abbrev-ref", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
        )
        branch = res.stdout.strip()

    # write pages (all files must have .md extension)
    for name, content in pages.items():
        page_path = work_dir / f"{name}.md"
        page_path.write_text(content, encoding="utf-8")

    # commit and push
    subprocess.run(
        ["git", "-C", str(work_dir), "add", "-A"], check=True
    )
    # only commit if changes exist
    diff = subprocess.run(
        ["git", "-C", str(work_dir), "diff", "--staged", "--quiet"],
        capture_output=True,
    )
    if diff.returncode != 0:
        subprocess.run(
            ["git", "-C", str(work_dir), "commit", "-m", message],
            check=True,
        )
        subprocess.run(
            ["git", "-C", str(work_dir), "push", "origin", branch],
            check=True,
        )
        print(f"✓ Wiki updated on branch '{branch}'")
    else:
        print("• No changes to push.")


# ----------------------------------------------------------------------
# CLI
# ----------------------------------------------------------------------

def push_command(args: argparse.Namespace) -> None:
    """Handle the 'push' subcommand."""
    files = args.files
    target = args.target
    pages: Dict[str, str] = {}

    for filepath in files:
        path = Path(filepath)
        if not path.exists():
            print(f"Error: file not found: {filepath}", file=sys.stderr)
            sys.exit(1)
        module_name = path.stem
        items = parse_module(path)
        md = generate_markdown(module_name, items)
        pages[module_name] = md

    if target == "mkdocs":
        push_to_mkdocs(args.output_dir, pages)
    elif target == "wiki":
        token = args.token or os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
        if not token:
            print(
                "Error: GitHub token required. Use --token or GH_TOKEN environment variable.",
                file=sys.stderr,
            )
            sys.exit(1)
        if not args.repo:
            print("Error: --repo is required for wiki target.", file=sys.stderr)
            sys.exit(1)
        push_to_wiki(
            repo=args.repo,
            token=token,
            pages=pages,
            branch=args.branch,
            message=args.message,
        )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="ghostdocs - Generate and push API documentation."
    )
    sub = parser.add_subparsers(dest="command", required=True)
    push_parser = sub.add_parser("push", help="Push documentation to wiki or mkdocs")
    push_parser.add_argument("files", nargs="+", help="Python files to document")
    push_parser.add_argument(
        "--target", "-t",
        choices=["wiki