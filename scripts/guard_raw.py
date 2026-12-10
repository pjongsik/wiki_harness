#!/usr/bin/env python3
"""PreToolUse hook — SSOT.md §1, §7: LLM 은 raw/ 를 읽기만 한다.

Claude Code 가 도구 호출 JSON 을 stdin 으로 넘긴다. raw/ 아래를 만들거나 고치거나
지우거나 옮기는 호출이면 종료 코드 2 로 막고, 이유를 stderr 로 돌려준다.
읽기(Read·Grep·Glob, cat·grep 등)는 막지 않는다.

셸 명령 검사는 휴리스틱이다. 빠져나간 변경은 validate.py 의 git 검사가 잡는다.
판단 중 예외가 나면 막는 쪽으로 실패한다(fail-closed).
"""
from __future__ import annotations

import json
import os
import re
import sys

try:
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

BLOCK_MSG = (
    "SSOT.md §1·§7 위반으로 차단: raw/ 는 근거층이며 LLM 에게 읽기 전용입니다. "
    "회의록·정정 메모 추가는 사람이 직접 합니다. 정정이 필요해 보이면 사람에게 알리세요."
)

FILE_TOOLS = {"Write": "file_path", "Edit": "file_path", "MultiEdit": "file_path",
              "NotebookEdit": "notebook_path"}
SHELL_TOOLS = {"Bash", "PowerShell"}

# 명령 안에서 raw 폴더를 가리키는 경로 조각 (raw/…, ./raw, …\raw\…, cd raw)
RAW_REF = re.compile(r"""(?:^|[\s"'=(:;&|/\\])raw(?=[/\\"'\s;&|)]|$)""", re.I)

# raw 를 언급하는 명령에 이것이 있으면 쓰기로 본다.
WRITE_VERBS = re.compile(
    r"""(?ix)
    (?:^|[\s;&|(`])(?:
        rm|rmdir|unlink|mv|touch|mkdir|truncate|chmod|chown|ln|dd|install|rsync|tee|shred|patch
      | sed\s+(?:-[a-z]*\s+)*-[a-z]*i | perl\s+(?:-[a-z]*\s+)*-[a-z]*i
      | remove-item|ri|del|erase|rd|move-item|mi|move|ren|rename|rename-item|rni
      | new-item|ni|md|set-content|sc|add-content|ac|clear-content|clc|out-file
      | set-itemproperty|robocopy|xcopy
      | git\s+(?:rm|mv|checkout|restore|reset|clean|stash|apply|am|revert|cherry-pick|merge|rebase|pull)
    )(?=$|[\s;&|)])
    """)

# raw 를 언급하는 인라인 스크립트(python -c, node -e 등) 안의 쓰기 API
INLINE_WRITE = re.compile(
    r"""(?x)
    open\([^)]*,\s*['"][^'"]*[wax+] | \.write_text\( | \.write_bytes\( | \.unlink\( | \.rename\(
  | \.replace\( | \.touch\( | \.mkdir\( | os\.(?:remove|unlink|rename|replace|makedirs|mkdir|rmdir)
  | shutil\. | writeFile | appendFile | unlinkSync | renameSync | rmSync | mkdirSync
  | \[IO\.File\]::(?:Write|Append|Delete|Move|Copy|Create)
    """)

COPY_VERB = re.compile(r"(?i)(?:^|[\s;&|(])(cp|copy|copy-item|cpi)\s+(.+?)(?=$|[;&|])")
REDIRECT_TO_RAW = re.compile(r""">{1,2}\s*["']?(?:[^\s"']*[/\\])?raw(?:[/\\]|["'\s]|$)""", re.I)


def to_native(p: str) -> str:
    m = re.match(r"^/([a-zA-Z])(/.*)?$", p)  # Git Bash 식 /d/… → D:/…
    if m and os.name == "nt":
        p = f"{m.group(1)}:{m.group(2) or '/'}"
    return p


def norm(p: str) -> str:
    return os.path.normcase(os.path.normpath(os.path.abspath(p)))


def inside(path: str, folder: str) -> bool:
    try:
        return os.path.commonpath([norm(path), norm(folder)]) == norm(folder)
    except ValueError:  # 다른 드라이브
        return False


def in_any_raw(path: str) -> bool:
    """경로의 조상 중 'raw' 폴더가 있고, 그 부모에 SSOT.md 가 있으면 근거층이다.
    CLAUDE_PROJECT_DIR 밖의 사본(git worktree 등)도 보호하기 위함."""
    p = os.path.abspath(path)
    while True:
        parent = os.path.dirname(p)
        if parent == p:
            return False
        if os.path.basename(p).lower() == "raw" and os.path.exists(os.path.join(parent, "SSOT.md")):
            return True
        p = parent


def file_tool_blocked(path: str, root: str, cwd: str) -> bool:
    if not path:
        return False
    path = to_native(path)
    if not os.path.isabs(path):
        path = os.path.join(cwd, path)
    return inside(path, os.path.join(root, "raw")) or in_any_raw(path)


def shell_blocked(cmd: str, root: str, cwd: str) -> str | None:
    """막아야 하면 이유, 아니면 None."""
    # cwd 가 이미 raw 안이면 경로 없이도 raw 를 고칠 수 있다.
    in_raw = inside(cwd, os.path.join(root, "raw")) or in_any_raw(cwd)
    if not (in_raw or RAW_REF.search(cmd)):
        return None
    if REDIRECT_TO_RAW.search(cmd) or (in_raw and re.search(r"(?<![0-9&])>{1,2}(?!&)", cmd)):
        return "raw 로 출력 리다이렉트"
    m = WRITE_VERBS.search(cmd)
    if m:
        return f"raw 를 언급하는 명령에 쓰기 명령 '{m.group(0).strip()}'"
    if INLINE_WRITE.search(cmd):
        return "raw 를 언급하는 인라인 스크립트에 파일 쓰기 API"
    for cm in COPY_VERB.finditer(cmd):
        args = [a for a in re.split(r"\s+", cm.group(2).strip()) if a and not a.startswith("-")]
        dest = args[-1] if args else ""
        dest = dest.strip("\"'")
        if (in_raw and dest) or re.search(r"(?:^|[/\\])raw(?:[/\\]|$)", dest, re.I):
            return f"raw 로 복사 ('{cm.group(1)}')"
    return None


def main():
    data = json.load(sys.stdin)
    tool = data.get("tool_name", "")
    tin = data.get("tool_input") or {}
    cwd = data.get("cwd") or os.getcwd()
    root = os.environ.get("CLAUDE_PROJECT_DIR") or cwd
    root = to_native(root)
    cwd = to_native(cwd)

    reason = None
    if tool in FILE_TOOLS:
        if file_tool_blocked(tin.get(FILE_TOOLS[tool], ""), root, cwd):
            reason = f"{tool} 로 raw/ 파일 변경"
    elif tool in SHELL_TOOLS:
        reason = shell_blocked(tin.get("command", ""), root, cwd)

    if reason:
        sys.stderr.write(f"{BLOCK_MSG} ({reason})\n")
        sys.exit(2)
    sys.exit(0)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:  # fail-closed
        sys.stderr.write(f"guard_raw.py 내부 오류로 차단합니다(fail-closed): {e!r}\n")
        sys.exit(2)
