from __future__ import annotations

import re
import unittest
from pathlib import Path

SKILLS_DIR = Path(__file__).resolve().parents[1] / "plugin/skills"
EXPECTED_SKILLS = {
    "agent-practice-builds",
    "bug-fix",
    "create-verification-skill",
    "investigate",
    "kill-comments",
    "local-code-review",
    "migrate-features",
    "mutation-testing",
    "perf-hillclimb",
    "route-task",
    "setup-strict-checks",
    "strict-python-checks",
    "strict-typescript-checks",
    "strict-rust-checks",
    "strict-shell-checks",
    "strict-qml-checks",
    "strict-lua-checks",
    "strict-config-checks",
    "upgrade-deps",
}
REPO_ROOT = SKILLS_DIR.parents[1]
ROUTER = "setup-strict-checks"
ENTRY = "agent-practice-builds"
MAX_DESCRIPTION = 1024
FENCE_RE = re.compile(r"^```[^\n]*\n(.*?)^```", re.MULTILINE | re.DOTALL)
SET_SHELL_RE = re.compile(r"^\s*set shell\s*:=.*$", re.MULTILINE)
COMPONENTS_RE = re.compile(r"Components: (\d+) skills")
LINK_RE = re.compile(r"\[[^\]]+\]\(([^)#]+)(?:#[^)]*)?\)")


def skill_dirs() -> list[Path]:
    return sorted(p for p in SKILLS_DIR.iterdir() if p.is_dir())


def strict_names() -> list[str]:
    return [p.name for p in skill_dirs() if p.name.startswith("strict-")]


def read_skill(name: str) -> str:
    return (SKILLS_DIR / name / "SKILL.md").read_text(encoding="utf-8")


def parse_frontmatter(path: Path) -> dict[str, str]:
    """Parse simple `key: value` lines between the first two `---` lines."""
    lines = path.read_text(encoding="utf-8").split("\n")
    if not lines or lines[0] != "---":
        raise AssertionError(f"{path}: missing opening '---' frontmatter line")
    try:
        end = lines.index("---", 1)
    except ValueError:
        raise AssertionError(f"{path}: missing closing '---' frontmatter line") from None
    fields: dict[str, str] = {}
    for line in lines[1:end]:
        if not line.strip():
            continue
        key, sep, value = line.partition(":")
        if not sep or key != key.strip() or not key:
            raise AssertionError(f"{path}: unparseable frontmatter line {line!r}")
        if key in fields:
            raise AssertionError(f"{path}: duplicate frontmatter key {key!r}")
        fields[key] = value.strip()
    return fields



class SkillPackageTests(unittest.TestCase):
    def test_expected_skills_exist(self) -> None:
        found = {p.name for p in skill_dirs()}
        self.assertEqual(found, EXPECTED_SKILLS)
        for name in sorted(found):
            skill_md = SKILLS_DIR / name / "SKILL.md"
            self.assertTrue(skill_md.is_file(), f"Missing {skill_md}")

    def test_frontmatter(self) -> None:
        for skill in skill_dirs():
            with self.subTest(skill=skill.name):
                path = skill / "SKILL.md"
                fields = parse_frontmatter(path)
                self.assertEqual(
                    set(fields), {"name", "description"}, f"{path}: frontmatter keys"
                )
                self.assertEqual(fields["name"], skill.name, f"{path}: name must equal directory")
                desc = fields["description"]
                self.assertTrue(desc, f"{path}: description is empty")
                self.assertTrue(desc.startswith("Use when"), f"{path}: description must start with 'Use when'")
                self.assertLessEqual(
                    len(desc), MAX_DESCRIPTION, f"{path}: description is {len(desc)} chars (max {MAX_DESCRIPTION})"
                )

    def test_router_mentions_every_strict_skill(self) -> None:
        names = strict_names()
        self.assertTrue(names, "no strict-* skills found")
        text = read_skill(ROUTER)
        for name in names:
            with self.subTest(skill=name):
                self.assertIn(name, text, f"{SKILLS_DIR / ROUTER / 'SKILL.md'} does not mention {name}")

    def test_entry_skill_mentions_router_and_strict_skills(self) -> None:
        text = read_skill(ENTRY)
        path = SKILLS_DIR / ENTRY / "SKILL.md"
        for name in [ROUTER, *strict_names()]:
            with self.subTest(skill=name):
                self.assertIn(name, text, f"{path} does not mention {name}")

    def test_just_ci_only_in_router_and_entry_skills(self) -> None:
        for skill in skill_dirs():
            if skill.name in {ROUTER, ENTRY}:
                continue
            with self.subTest(skill=skill.name):
                path = skill / "SKILL.md"
                self.assertNotIn(
                    "just ci",
                    path.read_text(encoding="utf-8"),
                    f"{path}: only the router and entry skills may mention 'just ci'",
                )

    def test_install_doc_component_count(self) -> None:
        path = REPO_ROOT / "docs/install.md"
        text = path.read_text(encoding="utf-8")
        matches = COMPONENTS_RE.findall(text)
        self.assertTrue(matches, f"{path}: missing 'Components: N skills'")
        count = len(skill_dirs())
        for found in matches:
            self.assertEqual(int(found), count, f"{path}: 'Components: {found} skills' but {count} skill directories")

    def test_language_skills_do_not_set_shell(self) -> None:
        for name in strict_names():
            with self.subTest(skill=name):
                path = SKILLS_DIR / name / "SKILL.md"
                hits = SET_SHELL_RE.findall(path.read_text(encoding="utf-8"))
                self.assertFalse(hits, f"{path}: language skills must not contain 'set shell :=' ({hits})")

    def test_justfile_blocks_use_sh_not_bash(self) -> None:
        for md in sorted(SKILLS_DIR.rglob("*.md")):
            with self.subTest(file=str(md.relative_to(SKILLS_DIR))):
                text = md.read_text(encoding="utf-8")
                for block in FENCE_RE.findall(text):
                    for line in SET_SHELL_RE.findall(block):
                        self.assertNotIn("bash", line, f"{md}: justfile block uses bash shell: {line.strip()}")
                        self.assertIn('"sh"', line, f"{md}: justfile block must use sh: {line.strip()}")

    def test_relative_markdown_links_resolve(self) -> None:
        for md in sorted(SKILLS_DIR.rglob("*.md")):
            text = md.read_text(encoding="utf-8")
            for target in LINK_RE.findall(text):
                if "://" in target or target.startswith("mailto:"):
                    continue
                resolved = (md.parent / target).resolve()
                self.assertTrue(resolved.exists(), f"Broken link {target!r} in {md}")
