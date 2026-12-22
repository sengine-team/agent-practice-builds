import re
import unittest
from pathlib import Path

SKILLS_DIR = Path(__file__).resolve().parents[1] / "plugin/skills"
EXPECTED_SKILLS = {
    "agent-practice-builds", "bug-fix", "create-verification-skill", "investigate",
    "kill-comments", "local-code-review", "migrate-features", "mutation-testing",
    "perf-hillclimb", "route-task", "setup-strict-checks", "strict-python-checks",
    "strict-typescript-checks", "strict-rust-checks", "strict-shell-checks",
    "strict-qml-checks", "strict-lua-checks", "strict-config-checks",
    "strict-html-checks", "strict-css-checks", "strict-js-checks", "strict-cpp-checks",
    "fuzz-testing", "property-ui-testing", "test-cleanup", "upgrade-deps",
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


def parse_frontmatter(path: Path, text: str) -> dict[str, str]:
    opening, _, body = text.partition("\n")
    if opening != "---":
        raise AssertionError(f"{path}: missing opening '---' frontmatter line")
    fields: dict[str, str] = {}
    for line in body.split("\n"):
        if line == "---":
            return fields
        if not line.strip():
            continue
        key, sep, value = line.partition(":")
        if not sep or key != key.strip() or not key:
            raise AssertionError(f"{path}: unparseable frontmatter line {line!r}")
        if key in fields:
            raise AssertionError(f"{path}: duplicate frontmatter key {key!r}")
        fields[key] = value.strip()
    raise AssertionError(f"{path}: missing closing '---' frontmatter line")


class SkillPackageTests(unittest.TestCase):
    def test_skill_files(self) -> None:
        skills = skill_dirs()
        self.assertEqual({skill.name for skill in skills}, EXPECTED_SKILLS)
        for skill in skills:
            path = skill / "SKILL.md"
            with self.subTest(file=path, check="frontmatter"):
                self.assertTrue(path.is_file(), f"Missing {path}")
                text = path.read_text(encoding="utf-8")
                fields = parse_frontmatter(path, text)
                self.assertEqual(set(fields), {"name", "description"}, f"{path}: frontmatter keys")
                self.assertEqual(fields["name"], skill.name, f"{path}: name must equal directory")
                desc = fields["description"]
                self.assertTrue(desc.startswith("Use when"), f"{path}: description must start with 'Use when'")
                self.assertLessEqual(len(desc), MAX_DESCRIPTION, f"{path}: description exceeds {MAX_DESCRIPTION} chars")
                with self.subTest(file=path, check="commands"):
                    if skill.name not in {ROUTER, ENTRY}:
                        self.assertNotIn("just ci", text, f"{path}: only the router and entry skills may mention 'just ci'")
                    if skill.name.startswith("strict-"):
                        self.assertIsNone(SET_SHELL_RE.search(text), f"{path}: language skills must not contain 'set shell :='")
                    need = {"fuzz-testing": ("Bolero", "FuzzTest", "Schemathesis", "SIGPIPE", "JSON-RPC"), "property-ui-testing": ("Bombadil", "SIGWINCH", "AT-SPI2", "QT_QPA_PLATFORM")}.get(skill.name)
                    if need:
                        self.assertTrue(all(term in text for term in need), f"{path}: missing required coverage terms")

    def test_skill_references(self) -> None:
        strict = [skill.name for skill in skill_dirs() if skill.name.startswith("strict-")]
        for skill, references in ((ROUTER, strict), (ENTRY, [ROUTER, *strict])):
            path = SKILLS_DIR / skill / "SKILL.md"
            text = path.read_text(encoding="utf-8")
            for reference in references:
                with self.subTest(skill=skill, reference=reference):
                    self.assertIn(reference, text, f"{path} does not mention {reference}")

    def test_wait_cpu_prerequisite_in_setup_skills(self) -> None:
        body = "@if command -v wait-for-cpu >/dev/null 2>&1; then wait-for-cpu; fi"
        for name in (ROUTER, ENTRY):
            text = (SKILLS_DIR / name / "SKILL.md").read_text(encoding="utf-8")
            with self.subTest(skill=name):
                self.assertIn("_wait-cpu:", text, f"{name}: missing _wait-cpu recipe")
                self.assertIn(body, text, f"{name}: missing wait-for-cpu no-op body")
                for recipe in ("test", "typecheck", "check", "ci", *(("fuzz", "test-ui-properties") if name == ENTRY else ())):
                    deps = [tok for line in text.splitlines() if re.match(rf"^{recipe}(?:\s+[^:#]*)?:", line) for tok in line.split(":", 1)[1].split("#", 1)[0].split()]
                    self.assertIn("_wait-cpu", deps, f"{name}: {recipe} must depend on _wait-cpu")

    def test_sidecar_build_path_in_entry_skill(self) -> None:
        text = (SKILLS_DIR / ENTRY / "SKILL.md").read_text(encoding="utf-8")
        self.assertTrue(all(n in text for n in ("## Sidecar build path", "APP_ROOT", "BUILD_SCRATCH_ROOT", "docs/features", "verify-app", "unowned")), "entry skill missing sidecar build path terms")

    def test_install_doc_component_count(self) -> None:
        path = REPO_ROOT / "docs/install.md"
        matches = COMPONENTS_RE.findall(path.read_text(encoding="utf-8"))
        self.assertTrue(matches, f"{path}: missing 'Components: N skills'")
        self.assertEqual({int(found) for found in matches}, {len(skill_dirs())}, f"{path}: Components count mismatch")

    def test_markdown_shell_blocks_and_relative_links(self) -> None:
        for md in sorted(SKILLS_DIR.rglob("*.md")):
            text = md.read_text(encoding="utf-8")
            with self.subTest(file=str(md.relative_to(SKILLS_DIR))):
                for block in FENCE_RE.findall(text):
                    for line in SET_SHELL_RE.findall(block):
                        self.assertNotIn("bash", line, f"{md}: justfile block uses bash shell: {line.strip()}")
                        self.assertIn('"sh"', line, f"{md}: justfile block must use sh: {line.strip()}")
            for target in LINK_RE.findall(text):
                if "://" not in target and not target.startswith("mailto:"):
                    with self.subTest(file=str(md.relative_to(SKILLS_DIR)), target=target):
                        self.assertTrue((md.parent / target).resolve().exists(), f"Broken link {target!r} in {md}")

    def test_bug_fix_requires_class_harness_step(self) -> None:
        text = (SKILLS_DIR / "bug-fix" / "SKILL.md").read_text(encoding="utf-8")
        required = (
            "name the harness/check change that catches this entire class of bug, "
            "or file a garden candidate"
        )
        self.assertIn(required, text)

    def test_systemd_user_podman_recipe_cleans_ephemeral_image(self) -> None:
        text = (SKILLS_DIR / ENTRY / "references/recipes.md").read_text(encoding="utf-8")
        section = text.split("## Verify a systemd user install in rootless Podman", 1)[1].split("\n## ", 1)[0]
        self.assertIn("--layers=false --force-rm", section)
        self.assertIn('podman rmi "$image"', section)
        self.assertIn("trap cleanup EXIT", section)
