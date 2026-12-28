"""Shipped skill packages (app/skills/<key>/SKILL.md + scripts); directory name = catalogue key."""

from __future__ import annotations

import ast
import hashlib
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent / "skills"

#: alias key in stored rows → catalogue key
RENAMED = {"calculation-unit-check": "calc-check"}

_FIELDS = ("name", "description", "when_to_use", "kinds", "required_tools", "version", "status",
           "stage", "entry", "post_check", "post_judge", "copy_check", "copy_kinds", "tables",
           "own_stage", "uses", "listed", "template", "checks", "check_options", "questions",
           "process")
#: check-skill stage: before (pre) or after (post) writing
STAGES = ("pre", "post")

#: drafts hidden unless settings.skill_drafts; then admin-private
_STATUSES = ("published", "draft")


class PackageError(ValueError):
    """SKILL.md unreadable as a package."""


@dataclass(frozen=True, slots=True)
class SkillPackage:
    key: str
    name: str
    description: str
    when_to_use: str
    kinds: tuple[str, ...]
    required_tools: tuple[str, ...]
    version: str
    body: str
    root: Path
    status: str = "published"
    #: script stem → first docstring line
    scripts: dict[str, str] = field(default_factory=dict)
    #: paths relative to root, upload order
    files: tuple[str, ...] = ()
    #: pre/post for server-run check skills
    stage: str = ""
    #: script imported by the server run
    entry: str = ""
    #: post-check scripts on every chat answer (<key>/<script>; bare = own)
    post_checks: tuple[str, ...] = ()
    #: also ask the judge for unsupported statements
    post_judge: bool = False
    #: copy check over answers; copy_kinds narrows it
    copy_check: bool = False
    copy_kinds: tuple[str, ...] = ()
    #: comparison-table answers: cells checked
    tables: bool = False
    #: post check in its own stage, not ground
    own_stage: bool = False
    #: judge focus for this skill
    judge_focus: str = ""
    #: shown in pickers
    listed: bool = True
    #: 템플릿 a document turn with this skill on writes into, when none is picked
    template: str = ""
    #: check skills attached while it is on (as an agent's `check_skills`)
    checks: tuple[str, ...] = ()
    #: trace strictness while it is on (`check_skills.CHECK_OPTIONS` names)
    check_options: tuple[str, ...] = ()
    #: 빠진 정보 질문 asked while it is on (`gap_questions.clean` rows)
    questions: tuple = ()
    #: 진행 과정 설정 while it is on, under an agent's own (`process_settings.clean`)
    process: dict | None = field(default=None, hash=False, compare=False)

    @property
    def draft(self) -> bool:
        return self.status == "draft"

    def spec(self) -> dict:
        """Catalogue entry for starter._SKILLS."""
        return {
            "draft": self.draft,
            "listed": self.listed,
            "key": self.key,
            "name": self.name,
            "description": self.description,
            "when_to_use": self.when_to_use,
            "kinds": list(self.kinds),
            "required_tools": list(self.required_tools),
            "version": self.version,
            "body": self.body,
        }

    def script_path(self, script: str) -> str | None:
        """Sandbox path of a package script, or None."""
        stem = script.strip().removesuffix(".py")
        if stem not in self.scripts:
            return None
        return f"skills/{self.key}/scripts/{stem}.py"

    def upload_files(self) -> list[tuple[str, bytes]]:
        """(sandbox name, bytes) for every package file."""
        return [(f"skills/{self.key}/{rel}", (self.root / rel).read_bytes()) for rel in self.files]

    @property
    def fingerprint(self) -> str:
        digest = hashlib.sha256()
        for name, data in self.upload_files():
            digest.update(name.encode())
            digest.update(hashlib.sha256(data).digest())
        return digest.hexdigest()[:16]


class _PlainLoader(yaml.SafeLoader):
    """YAML without aliases: a few nested ones expand to more than memory holds."""

    def compose_node(self, parent, index):
        if self.check_event(yaml.events.AliasEvent):
            raise PackageError("front matter may not use YAML aliases")
        return super().compose_node(parent, index)


def split_front_matter(text: str) -> tuple[dict, str]:
    if not text.startswith("---"):
        raise PackageError("SKILL.md must open with a --- front matter block")
    _, _, rest = text.partition("\n")
    head, marker, body = rest.partition("\n---")
    if not marker:
        raise PackageError("front matter is not closed")
    try:
        meta = yaml.load(head, Loader=_PlainLoader) or {}  # noqa: S506 — a SafeLoader
    except (ValueError, RecursionError) as exc:
        # an impossible date, or brackets nested past the parser
        raise PackageError("front matter does not parse") from exc
    if not isinstance(meta, dict):
        raise PackageError("front matter must be a mapping")
    return meta, body.partition("\n")[2].strip()


def _summary(path: Path) -> str:
    try:
        doc = ast.get_docstring(ast.parse(path.read_text(encoding="utf-8"))) or ""
    except SyntaxError as exc:
        raise PackageError(f"{path.name} does not parse") from exc
    return doc.strip().splitlines()[0] if doc.strip() else ""


def load(root: Path) -> SkillPackage:
    meta, body = split_front_matter((root / "SKILL.md").read_text(encoding="utf-8"))
    missing = [name for name in ("name", "description", "when_to_use") if not meta.get(name)]
    if missing:
        raise PackageError(f"{root.name}: missing {', '.join(missing)}")
    unknown = set(meta) - set(_FIELDS)
    if unknown:
        raise PackageError(f"{root.name}: unknown fields {', '.join(sorted(unknown))}")
    status = str(meta.get("status") or "published").strip()
    if status not in _STATUSES:
        raise PackageError(f"{root.name}: status must be one of {', '.join(_STATUSES)}")
    stage = str(meta.get("stage") or "").strip()
    if stage and stage not in STAGES:
        raise PackageError(f"{root.name}: stage must be one of {', '.join(STAGES)}")
    post_checks = _post_checks(root.name, meta.get("post_check"))
    scripts_dir = root / "scripts"
    scripts = {
        path.stem: _summary(path)
        for path in sorted(scripts_dir.glob("*.py"))
        if not path.name.startswith("_")
    } if scripts_dir.is_dir() else {}
    files = ["SKILL.md"] + [
        str(path.relative_to(root))
        for folder in ("scripts", "resources")
        if (root / folder).is_dir()
        for path in sorted((root / folder).rglob("*"))
        if path.is_file() and "__pycache__" not in path.parts
    ]
    return SkillPackage(
        key=root.name,
        name=str(meta["name"]).strip(),
        description=" ".join(str(meta["description"]).split()),
        when_to_use=" ".join(str(meta["when_to_use"]).split()),
        kinds=tuple(meta.get("kinds") or ("chat",)),
        required_tools=tuple(meta.get("required_tools") or ()),
        version=str(meta.get("version") or "1.0.0"),
        body=body,
        root=root,
        status=status,
        scripts=scripts,
        files=tuple(files),
        stage=stage,
        entry=str(meta.get("entry") or "").strip(),
        post_checks=post_checks,
        post_judge=bool(meta.get("post_judge")),
        copy_check=bool(meta.get("copy_check")),
        copy_kinds=tuple(str(k) for k in meta.get("copy_kinds") or ()),
        tables=bool(meta.get("tables")),
        own_stage=bool(meta.get("own_stage")),
        judge_focus=(" ".join(str(meta["post_judge"]).split())
                     if isinstance(meta.get("post_judge"), str) else ""),
        listed=meta.get("listed", True) is not False,
        **_document_fields(root.name, meta),
    )


def _document_fields(key: str, meta: dict) -> dict:
    """`template`, `checks`, `check_options`, `questions`, `process` as `skill_specs` validates
    them for a person's skill; a bad value fails the package."""
    from app.services import skill_specs

    raw = {name: meta[name] for name in skill_specs.DOCUMENT_FIELDS if name in meta}
    if not raw:
        return {}
    fields, errors = skill_specs.validate_document(raw)
    if errors:
        raise PackageError(f"{key}: {errors[0]}")
    return {"template": fields["template"], "checks": tuple(fields["checks"]),
            "check_options": tuple(fields["check_options"]),
            "questions": tuple(fields["questions"]), "process": fields["process"] or None}


def _post_checks(key: str, raw) -> tuple[str, ...]:
    """post_check list as <key>/<script> (bare = own key)."""
    items = [raw] if isinstance(raw, str) else list(raw or [])
    out = []
    for item in items:
        text = str(item or "").strip()
        if not text:
            continue
        if not re.fullmatch(r"(?:[a-z0-9-]{1,60}/)?[a-z0-9_]{1,40}", text):
            raise PackageError(f"{key}: post_check {text!r} must be <script> or <key>/<script>")
        out.append(text if "/" in text else f"{key}/{text}")
    return tuple(dict.fromkeys(out))


@lru_cache(maxsize=1)
def packages() -> dict[str, SkillPackage]:
    """All packages by key."""
    if not ROOT.is_dir():
        return {}
    return {
        path.name: load(path)
        for path in sorted(ROOT.iterdir())
        if path.is_dir() and (path / "SKILL.md").is_file()
    }


def package_for(key: str | None) -> SkillPackage | None:
    """Package for a catalogue key or its alias."""
    if not key:
        return None
    key = key.strip()
    return packages().get(RENAMED.get(key, key))


def listed(key: str | None) -> bool:
    """Whether a key is shown in pickers; True without a package."""
    package = package_for(key)
    return package.listed if package is not None else True


def drafts_enabled() -> bool:
    from app.core.config import settings

    return bool(settings.skill_drafts)


def offered() -> list[SkillPackage]:
    """Offered packages (drafts only if enabled)."""
    drafts = drafts_enabled()
    return [package for package in packages().values() if drafts or not package.draft]


def find(skill: str) -> SkillPackage | None:
    """Offered package by key or shipped name."""
    text = skill.strip().strip("「」\"'")
    found = package_for(text)
    if found is None:
        found = next((pkg for pkg in packages().values() if pkg.name == text), None)
    if found is not None and found.draft and not drafts_enabled():
        return None
    return found


def post_checked() -> list[SkillPackage]:
    """Packages with post-check scripts."""
    return [package for package in packages().values() if package.post_checks]


def checks(stage: str) -> list[SkillPackage]:
    """Check skills of one stage."""
    return [package for package in packages().values() if package.stage == stage]


def catalog_specs() -> list[dict]:
    return [package.spec() for package in offered()]


def scripted() -> list[SkillPackage]:
    """Offered packages with at least one script."""
    return [package for package in offered() if package.scripts]


def script_names(key: str | None) -> list[str]:
    package = package_for(key)
    return sorted(package.scripts) if package else []
