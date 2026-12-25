#!/usr/bin/env python3
"""Sync or install the scriptflows skills.

  python install_skills.py --sync-repo            # skills/ -> .claude/skills, .agents/skills, .agent/skills
  python install_skills.py --target claude        # copy into ~/.claude/skills (also: codex, antigravity, all)
  python install_skills.py --target all --force   # overwrite skills that are already installed

The skills call the tools in this repository, so set SCRIPTFLOWS_DIR to this folder
(the global install prints the command to do it).
"""
from __future__ import annotations

import argparse
import shutil
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
SKILLS_SRC = REPO_ROOT / "skills"
SKILL_NAMES = ("sf-script-to-video", "sf-splat-character", "sf-frame", "sf-setup")
REPO_AGENT_DIRS = [
    REPO_ROOT / ".agent" / "skills",
    REPO_ROOT / ".agents" / "skills",
    REPO_ROOT / ".claude" / "skills",
]


def copy_skill_tree(src: Path, dst: Path) -> None:
    if dst.exists() or dst.is_symlink():
        if dst.is_symlink() or dst.is_file():
            dst.unlink()
        else:
            shutil.rmtree(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"))


def sync_repo() -> None:
    for agent_dir in REPO_AGENT_DIRS:
        for name in SKILL_NAMES:
            src = SKILLS_SRC / name
            if not src.exists():
                raise FileNotFoundError(f"Missing canonical skill: {src}")
            copy_skill_tree(src, agent_dir / name)
        print(f"[sync-repo] Updated {agent_dir.relative_to(REPO_ROOT)}")


def global_target_dirs(target: str) -> list[tuple[str, Path]]:
    home = Path.home()
    mapping = {
        "antigravity": home / ".gemini" / "config" / "skills",
        "claude": home / ".claude" / "skills",
        "codex": home / ".codex" / "skills",
    }
    if target == "all":
        return list(mapping.items())
    return [(target, mapping[target])]


def install_global(target: str, force: bool = False) -> None:
    for label, root_dir in global_target_dirs(target):
        installed = 0
        for name in SKILL_NAMES:
            dst = root_dir / name
            if (dst.exists() or dst.is_symlink()) and not force:
                print(f"[install] Skipped existing {dst} (pass --force to overwrite)")
                continue
            copy_skill_tree(SKILLS_SRC / name, dst)
            installed += 1
        print(f"[install] Installed {installed}/{len(SKILL_NAMES)} skills for {label} -> {root_dir}")
    print(f'[install] The skills run the tools in this folder. Set it once:  setx SCRIPTFLOWS_DIR "{REPO_ROOT}"')


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync or install scriptflows skills.")
    parser.add_argument("--sync-repo", action="store_true",
                        help="Synchronize .agent/skills, .agents/skills and .claude/skills from skills/.")
    parser.add_argument("--target", choices=("all", "antigravity", "claude", "codex"),
                        help="Install the skills into a global agent skill directory.")
    parser.add_argument("--force", action="store_true", help="Overwrite skills that are already installed.")
    args = parser.parse_args()
    if not args.sync_repo and not args.target:
        parser.print_help()
        return
    if args.sync_repo:
        sync_repo()
    if args.target:
        install_global(args.target, force=args.force)


if __name__ == "__main__":
    main()
