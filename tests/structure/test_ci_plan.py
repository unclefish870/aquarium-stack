"""REL-06, QUA-11, QUA-14: what the plan job of the CI runs, in the template and in a project."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, cast

import pytest
import yaml

import prune
import workflow

ROOT = Path(__file__).resolve().parents[2]
CI = ROOT / ".github/workflows/ci.yml"
WORKFLOW = ROOT / "scripts/workflow.py"

pytestmark = [
    pytest.mark.texts,
    pytest.mark.skipif(not CI.is_file(), reason="the project has no GitHub CI (REL-11)"),
]

REPO = "owner/project"
# The template in its own folder is the first; a job of the other settles its checkout on it.
_VARIANTS = (workflow.FOLDER_VARIANT, "lagoon")


def _local(run: str) -> str:
    """A step's commands as they run here: the workflow script by its path in this repository."""
    return run.replace("scripts/workflow.py", str(WORKFLOW))


def test_the_plan_step_writes_what_the_workflow_script_plans() -> None:
    steps = yaml.safe_load(CI.read_text(encoding="utf-8"))["jobs"]["plan"]["steps"]
    run = next(step["run"] for step in steps if step.get("id") == "plan")
    assert run.strip() == 'python3 scripts/workflow.py plan >> "$GITHUB_OUTPUT"'


def _plan(tmp_path: Path, *, template: bool, **case: str) -> dict[str, str]:
    work = tmp_path / "repo"
    (work / "config/build").mkdir(parents=True)
    (work / ".github/workflows").mkdir(parents=True)
    (work / "config/build/targets.toml").write_text(
        '[toolchain]\narchitectures = ["x86_64", "aarch64"]\n', encoding="utf-8"
    )
    (work / "config/build/gates.toml").write_text(
        f'package = "{case.get("package", "complete")}"\n', encoding="utf-8"
    )
    if template:
        (work / ".github/workflows/standards-release.yml").write_text("name: x\n", encoding="utf-8")
        for variant in _VARIANTS:
            (work / "variants" / variant).mkdir(parents=True)
    tools = Path(sys.executable).parent  # no `gh`: what the plan asks GitHub, it does not learn
    if "changed" in case:
        tools = tmp_path / "bin"
        tools.mkdir()
        files = [{"filename": name} for name in case["changed"].split()]
        # The last green run on main, then the files changed since a commit.
        gh = (
            f"#!{sys.executable}\nimport sys\nruns = any('/runs' in one for one in sys.argv)\n"
            f"print({case.get('green', 'a' * 40)!r} if runs else "
            f"{json.dumps(json.dumps({'files': files}))})\n"
        )
        (tools / "gh").write_text(gh, encoding="utf-8")
        (tools / "gh").chmod(0o755)
    env = {
        "PATH": str(tools),
        "PR_BASE_SHA": "a" * 40 if case["event"] == "pull_request" else "",
        "PR_HEAD_SHA": "b" * 40 if case["event"] == "pull_request" else "",
        "GITHUB_SHA": "b" * 40,
        "EVENT_NAME": case["event"],
        "REF": case["ref"],
        "INPUT_MODE": case.get("mode", "auto"),
        "INPUT_PACKAGE": case.get("input_package", ""),
        "VAR_PROFILE": "",
        "IS_PRIVATE": case.get("private", "false"),
        "PR_HEAD_REPO": case.get("head_repo", ""),
        "PR_HEAD_REF": case.get("head_ref", ""),
        "REPO_FULL_NAME": REPO,
    }
    out = subprocess.run(  # noqa: S603 - the plan script of ci.yml on a temporary tree
        [sys.executable, str(WORKFLOW), "plan"],
        cwd=work,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    shutil.rmtree(work)
    return dict(line.split("=", 1) for line in out.splitlines())


def _jobs(matrix: list[dict[str, str]]) -> list[tuple[str, str, str]]:
    return [(job["arch"], job.get("variant", ""), job["part"]) for job in matrix]


def _summary(plan: dict[str, str]) -> tuple[str, str, str, str]:
    return plan["run"], plan["mode"], plan["mutation_enabled"], plan["mutation_all"]


# The parts of the short check of a pull request to the template (MAINTAINING.md).
_SHORT = ("static", "unit-1/2", "unit-2/2")


@pytest.mark.parametrize(
    ("case", "kwargs", "expected"),
    [
        (
            "template push to a branch",
            {"event": "push", "ref": "refs/heads/fix-x"},
            ("false", "check", "false", "false"),
        ),
        (
            "template push to main",
            {"event": "push", "ref": "refs/heads/main"},
            ("true", "check", "false", "false"),
        ),
        (
            "template tag",
            {"event": "push", "ref": "refs/tags/v1.3.0"},
            ("false", "check", "false", "false"),
        ),
        (
            "template pull request",
            {
                "event": "pull_request",
                "ref": "refs/pull/7/merge",
                "head_ref": "fix-x",
                "head_repo": REPO,
            },
            ("true", "check", "false", "false"),
        ),
        (
            "template release pull request",
            {
                "event": "pull_request",
                "ref": "refs/pull/8/merge",
                "head_ref": "release-1.3.0",
                "head_repo": REPO,
            },
            ("true", "full", "true", "true"),
        ),
        (
            "template pull request of a release candidate: never the long run",
            {
                "event": "pull_request",
                "ref": "refs/pull/8/merge",
                "head_ref": "release-1.3.0-rc.1",
                "head_repo": REPO,
            },
            ("true", "check", "false", "false"),
        ),
        (
            "release branch of a fork",
            {
                "event": "pull_request",
                "ref": "refs/pull/9/merge",
                "head_ref": "release-1.3.0",
                "head_repo": "a/fork",
            },
            ("true", "check", "false", "false"),
        ),
        (
            "branch that only starts like a release",
            {
                "event": "pull_request",
                "ref": "refs/pull/9/merge",
                "head_ref": "release-notes",
                "head_repo": REPO,
            },
            ("true", "check", "false", "false"),
        ),
        (
            "template full by hand",
            {"event": "workflow_dispatch", "ref": "refs/heads/main", "mode": "full"},
            ("true", "full", "true", "true"),
        ),
        (
            "template check by hand",
            {"event": "workflow_dispatch", "ref": "refs/heads/fix-x", "mode": "check"},
            ("true", "check", "false", "false"),
        ),
        (
            "template auto by hand on main",
            {"event": "workflow_dispatch", "ref": "refs/heads/main"},
            ("true", "check", "false", "false"),
        ),
    ],
)
def test_template_checks_every_pull_request_and_runs_everything_for_a_release(
    tmp_path: Path, case: str, kwargs: dict[str, str], expected: tuple[str, str, str, str]
) -> None:
    assert _summary(_plan(tmp_path, template=True, **kwargs)) == expected, case


@pytest.mark.parametrize(
    ("case", "kwargs", "expected"),
    [
        (
            "project push to a branch",
            {"event": "push", "ref": "refs/heads/fix-x"},
            ("true", "check", "true", "false"),
        ),
        (
            "project push to main, where a milestone ends",
            {"event": "push", "ref": "refs/heads/main"},
            ("true", "verify", "true", "false"),
        ),
        (
            "project tag",
            {"event": "push", "ref": "refs/tags/v0.2.0"},
            ("true", "full", "true", "false"),
        ),
        (
            "project pull request",
            {
                "event": "pull_request",
                "ref": "refs/pull/3/merge",
                "head_ref": "fix-x",
                "head_repo": REPO,
            },
            ("true", "check", "true", "false"),
        ),
        (
            "project auto by hand on main",
            {"event": "workflow_dispatch", "ref": "refs/heads/main"},
            ("true", "verify", "true", "false"),
        ),
        (
            "project full by hand on main",
            {"event": "workflow_dispatch", "ref": "refs/heads/main", "mode": "full"},
            ("true", "full", "true", "false"),
        ),
        (
            "project auto by hand on a branch",
            {"event": "workflow_dispatch", "ref": "refs/heads/fix-x"},
            ("true", "check", "true", "false"),
        ),
        (
            "project branch named like a release",
            {
                "event": "pull_request",
                "ref": "refs/pull/4/merge",
                "head_ref": "release-0.2.0",
                "head_repo": REPO,
            },
            ("true", "check", "true", "false"),
        ),
    ],
)
def test_a_project_runs_its_ci_on_every_push_and_never_the_whole_mutation_suite(
    tmp_path: Path, case: str, kwargs: dict[str, str], expected: tuple[str, str, str, str]
) -> None:
    assert _summary(_plan(tmp_path, template=False, **kwargs)) == expected, case


@pytest.mark.parametrize(
    ("package", "by_hand", "expected"),
    [
        ("light", "", ("light", "false")),
        ("standard", "", ("standard", "false")),
        ("heavy", "", ("heavy", "true")),
        ("complete", "auto", ("complete", "true")),
        ("standard", "heavy", ("heavy", "true")),
        ("heavy", "light", ("light", "false")),
    ],
)
def test_the_test_package_decides_about_mutation_testing_in_a_project(
    tmp_path: Path, package: str, by_hand: str, expected: tuple[str, str]
) -> None:
    """QUA-11, QUA-14: `heavy` and `complete` have it; a run by hand may take another package."""
    plan = _plan(
        tmp_path,
        template=False,
        event="workflow_dispatch",
        ref="refs/heads/fix-x",
        package=package,
        input_package=by_hand,
    )
    assert (plan["package"], plan["mutation_enabled"]) == expected


def test_the_mode_by_hand_names_what_auto_runs_in_a_project_and_in_the_template() -> None:
    """What the plan does with `auto`, as the cases above prove it, is what the form says."""
    workflow = yaml.safe_load(CI.read_text(encoding="utf-8"))
    on = workflow.get("on", workflow.get(True))  # YAML 1.1 reads the key `on` as true
    assert on["workflow_dispatch"]["inputs"]["mode"]["description"] == (
        "Gate mode: auto (a project: check on branches, verify on main, full on tags;"
        " the template: check), check, verify or full"
    )


def test_a_run_that_tests_nothing_never_carries_the_name_of_the_required_check() -> None:
    status = yaml.safe_load(CI.read_text(encoding="utf-8"))["jobs"]["status"]
    assert (
        status["name"]
        == "${{ needs.plan.outputs.run == 'false' && 'CI status (not run)' || 'CI status' }}"
    )


@pytest.mark.parametrize(
    ("template", "private", "parts"),
    [
        (True, "false", _SHORT),
        (False, "false", ("unit", "integration", "image")),
        (True, "true", _SHORT),
        (False, "true", ("whole",)),
    ],
)
def test_check_runs_its_parts_side_by_side_only_in_the_public_profile(
    tmp_path: Path, template: bool, private: str, parts: tuple[str, ...]
) -> None:
    """A project has no tests of the pruned program (`tests/template/`): no part runs nothing.

    A pull request to the template runs the short check on both architectures (MAINTAINING.md).
    """
    plan = _plan(
        tmp_path,
        template=template,
        event="pull_request",
        ref="refs/pull/3/merge",
        head_ref="fix-x",
        head_repo=REPO,
        private=private,
    )
    arches = ("x86_64",) if private == "true" and not template else ("x86_64", "aarch64")
    variants = ("", "lagoon") if template else ("",)
    expected = [(arch, variant, part) for arch in arches for variant in variants for part in parts]
    assert _jobs(json.loads(plan["check_matrix"])) == expected


# aquarium:begin variant layout
_TESTED = "c" * 40  # the head of the release branch


def _after_a_release(tmp_path: Path, **case: str) -> list[tuple[str, str, str]]:
    """The jobs of `check` on main for the squashed commit of a pull request, asked from `gh`."""
    version = case.get("version", "1.3.0")
    work = tmp_path / "repo"
    (work / "config/build").mkdir(parents=True)
    (work / ".github/workflows").mkdir(parents=True)
    (work / "config/build/targets.toml").write_text(
        f'[standards]\nversion = "{version}"\n[toolchain]\narchitectures = ["x86_64", "aarch64"]\n',
        encoding="utf-8",
    )
    (work / ".github/workflows/standards-release.yml").write_text("name: x\n", encoding="utf-8")
    for variant in _VARIANTS:
        (work / "variants" / variant).mkdir(parents=True)
        (work / "variants" / variant / "README.md").write_text("x\n", encoding="utf-8")
    _git(work, "init", "-q", "-b", "main")
    _git(work, "add", "--all")
    _git(work, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q",
         "-m", f"chore(release): prepare v{version} (#9)")  # fmt: skip
    commit, tree = _git(work, "rev-parse", "HEAD"), _git(work, "rev-parse", "HEAD^{tree}")
    pull = {
        "merged_at": "2026-12-20T09:00:00Z",
        "merge_commit_sha": commit,
        "base": {"ref": "main"},
        "head": {
            "ref": case.get("branch", f"release-{version}"),
            "sha": _TESTED,
            "repo": {"full_name": case.get("head_repo", REPO)},
        },
    }
    answers = {
        f"commits/{commit}/pulls": json.dumps([pull]),
        f"commits/{_TESTED}": json.dumps({"commit": {"tree": {"sha": case.get("tree", tree)}}}),
        "event=pull_request": case.get("green", "41"),
        "runs/41/jobs": case.get("mutants", "7"),
        "event=push": "a" * 40,
        "/compare/": json.dumps({"files": [{"filename": "src/app/bootstrap.py"}]}),
    }
    if "silent" in case:
        del answers[case["silent"]]
    tools = tmp_path / "bin"
    tools.mkdir()
    (tools / "gh").write_text(
        f"#!{sys.executable}\nimport sys\nasked = ' '.join(sys.argv)\n"
        f"found = [text for part, text in {answers!r}.items() if part in asked]\n"
        "print(found[0]) if found else sys.exit('gh: HTTP 502')\n",
        encoding="utf-8",
    )
    (tools / "gh").chmod(0o755)
    env = {
        "PATH": f"{tools}:{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "GITHUB_SHA": commit,
        "EVENT_NAME": "push",
        "REF": "refs/heads/main",
        "REPO_FULL_NAME": REPO,
    }
    out = subprocess.run(  # noqa: S603 - the plan script of ci.yml on a temporary tree
        [sys.executable, str(WORKFLOW), "plan"],
        cwd=work,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    plan = dict(line.split("=", 1) for line in out.splitlines())
    assert (plan["run"], plan["mode"], plan["mutation_enabled"]) == ("true", "check", "false")
    assert [job["arch"] for job in json.loads(plan["arch_matrix"])] == ["x86_64", "aarch64"]
    return _jobs(json.loads(plan["check_matrix"]))


def test_main_runs_only_the_static_checks_after_a_release_its_pull_request_tested(
    tmp_path: Path,
) -> None:
    """The long run of the pull request tested the same tree; main needs its dev images."""
    assert _after_a_release(tmp_path) == [("x86_64", "", "static"), ("aarch64", "", "static")]


@pytest.mark.parametrize(
    ("label", "case"),
    [
        ("a release candidate ran the short check only", {"version": "1.3.0-rc.1"}),
        ("the pull request of another branch", {"branch": "fix-x"}),
        ("a branch of that name in a fork", {"head_repo": "a/fork"}),
        ("another tree than the one tested", {"tree": "d" * 40}),
        ("no green run of the pull request", {"green": ""}),
        ("a green run without every mutant", {"mutants": ""}),
        ("GitHub does not name the pull request", {"silent": "event=pull_request"}),
        ("GitHub does not name the jobs", {"silent": "runs/41/jobs"}),
        ("GitHub answers something else", {"mutants": "7", "tree": ""}),
    ],
)
def test_main_runs_everything_in_every_other_case(
    tmp_path: Path, label: str, case: dict[str, str]
) -> None:
    jobs = _after_a_release(tmp_path, **case)
    assert {variant for _, variant, _ in jobs} == {"", "lagoon"}, label
    parts = [part for arch, variant, part in jobs if (arch, variant) == ("x86_64", "")]
    assert parts == [*workflow._MERGE_PARTS], label


# aquarium:end variant layout
def test_a_push_in_the_template_never_cancels_the_run_of_its_pull_request() -> None:
    """The group follows the plan's rule: the template by its release workflow, forks included."""
    group = yaml.safe_load(CI.read_text(encoding="utf-8"))["concurrency"]["group"]
    template = (ROOT / ".github/workflows/standards-release.yml").is_file()
    assert ("${{ github.event_name == 'push' && 'push-' || '' }}" in group) is template
    assert "is_template" not in group


def test_a_red_job_never_stops_the_others_of_its_run() -> None:
    """REL-06: only a run that went on to its end shows everything that is red."""
    matrices = {
        f"{workflow.name}: {name}": job["strategy"].get("fail-fast", True)
        for workflow in sorted(CI.parent.glob("*.yml"))
        for name, job in yaml.safe_load(workflow.read_text(encoding="utf-8"))["jobs"].items()
        if "matrix" in job.get("strategy", {})
    }
    assert "ci.yml: check" in matrices
    assert {name: stops for name, stops in matrices.items() if stops} == {}


def _step(job: str, name: str) -> dict[str, Any]:
    steps = yaml.safe_load(CI.read_text(encoding="utf-8"))["jobs"][job]["steps"]
    return cast("dict[str, Any]", next(step for step in steps if step.get("name") == name))


def _git(repo: Path, *args: str) -> str:
    env = {"PATH": os.environ["PATH"], "HOME": str(repo.parent), "GIT_CONFIG_NOSYSTEM": "1"}
    return subprocess.run(  # noqa: S603 - fixed git calls on a temporary repository
        ["git", "-C", str(repo), *args],  # noqa: S607 - git from PATH
        env=env,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


@pytest.mark.parametrize(
    ("event", "ref", "recorded"),
    [
        ("workflow_dispatch", "refs/heads/main", False),
        ("push", "refs/heads/main", False),
        ("workflow_dispatch", "refs/tags/v1.3.0", False),
        ("workflow_dispatch", "refs/heads/fix-x", True),
        ("push", "refs/heads/fix-x", True),
    ],
)
def test_check_on_main_itself_tests_everything(
    tmp_path: Path, event: str, ref: str, recorded: bool
) -> None:
    """On main and its tags the merge-base is the commit itself: as the green tree, nothing ran."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q",
         "--allow-empty", "-m", "chore: start")  # fmt: skip
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    step = _step("check", "Record merge-base as green tree")
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "EVENT_NAME": event, "REF": ref}
    subprocess.run(  # noqa: S603 - the step of ci.yml on a temporary repository
        ["bash", "-c", _local(step["run"])],  # noqa: S607 - bash from PATH
        cwd=repo,
        env={**env, "PR_BASE_SHA": "", "PUSH_BEFORE": ""},
        check=True,
    )
    assert (repo / ".git/aquarium/green").is_file() is recorded


# The run whose status is checked, on commit `aaa`, in its first attempt; its jobs were canceled
# at 10:05.
_RUN = {
    "id": 100,
    "event": "pull_request",
    "head_branch": "fix-x",
    "head_sha": "aaa",
    "head_repository": {"full_name": REPO},
    "run_attempt": 1,
    "run_started_at": "2026-12-18T10:00:00Z",
}
# The result GitHub gives a canceled job, in its spelling.
_CANCEL = "cancel" + "led"
_CANCELED: dict[str, object] = {"conclusion": _CANCEL, "completed_at": "2026-12-18T10:05:00Z"}


def _newer(**changed: object) -> dict[str, object]:
    """A newer run of the same branch on commit `bbb`, started before the cancellation."""
    return {**_RUN, "id": 101, "head_sha": "bbb", "created_at": "2026-12-18T10:04:00Z", **changed}


def _status(
    tmp_path: Path,
    results: dict[str, str],
    jobs: list[dict[str, object]],
    runs: list[object],
    run: dict[str, object] | None = None,
) -> int:
    """The exit code of the status step, with a `gh` that answers from the given runs and jobs.

    Like GitHub, the stand-in filters the runs of the branch by their event only when asked.
    """
    answers = tmp_path / "answers.json"
    answers.write_text(
        json.dumps({"run": run or _RUN, "jobs": jobs, "runs": runs}), encoding="utf-8"
    )
    fake = tmp_path / "bin" / "gh"
    fake.parent.mkdir()
    fake.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        f"answers = json.loads(open({str(answers)!r}).read())\n"
        "args = ' '.join(sys.argv[1:])\n"
        "if '/jobs' in args:\n"
        "    print(json.dumps({'jobs': answers['jobs']}))\n"
        "elif 'workflows/ci.yml/runs' in args:\n"
        "    event = next((a[6:] for a in sys.argv if a.startswith('event=')), None)\n"
        "    runs = [r for r in answers['runs'] if event in (None, r['event'])]\n"
        "    print(json.dumps({'workflow_runs': runs}))\n"
        "else:\n"
        "    print(json.dumps(answers['run']))\n",
        encoding="utf-8",
    )
    fake.chmod(0o755)
    step = _step("status", "Verify every required CI job passed")
    env = {
        "PATH": f"{fake.parent}:{Path(sys.executable).parent}:/usr/bin:/bin",
        "PLAN_RESULT": "success",
        "PREPARE_RESULT": "success",
        "CHECK_RESULT": "success",
        "FULL_RESULT": "skipped",
        "MUTATION_RESULT": "success",
        "MUTATION_SCORE_RESULT": "skipped",
        "RUN": "true",
        "MUTATION_ENABLED": "true",
        "MUTATION_ALL": "false",
        "MODE": "check",
        "TEMPLATE": "true",
        "REF": "refs/pull/7/merge",
        "GH_TOKEN": "x",
        "GH_REPO": REPO,
        "RUN_ID": "100",
        **results,
    }
    return subprocess.run(  # noqa: S603 - the step of ci.yml with a stand-in for gh
        ["bash", "-c", _local(step["run"])],  # noqa: S607 - bash from PATH
        env=env,
        capture_output=True,
        check=False,
    ).returncode


@pytest.mark.parametrize(
    ("case", "results", "github", "code"),
    [
        ("all green", {}, ([], []), 0),
        ("a failed check", {"CHECK_RESULT": "failure"}, ([], []), 1),
        (
            "a failed check beside a canceled mutation, with a newer run",
            {"CHECK_RESULT": "failure", "MUTATION_RESULT": _CANCEL},
            ([_CANCELED], [_newer()]),
            1,
        ),
        (
            "replaced by a newer run of its pull request",
            {"CHECK_RESULT": _CANCEL, "MUTATION_RESULT": _CANCEL},
            ([_CANCELED], [_newer()]),
            0,
        ),
        (
            "only a push run that tests nothing came later",
            {"CHECK_RESULT": _CANCEL},
            ([_CANCELED], [_newer(event="push")]),
            1,
        ),
        (
            "GitHub names no time of the cancellation",
            {"CHECK_RESULT": _CANCEL},
            (
                [{"conclusion": _CANCEL, "completed_at": None}],
                [_newer(created_at="2026-12-18T12:00:00Z")],
            ),
            1,
        ),
        (
            "canceled by hand, a newer run only later",
            {"CHECK_RESULT": _CANCEL},
            ([_CANCELED], [_newer(created_at="2026-12-18T12:00:00Z")]),
            1,
        ),
        (
            "a newer run of the same commit",
            {"CHECK_RESULT": _CANCEL},
            ([_CANCELED], [_newer(head_sha="aaa")]),
            1,
        ),
        (
            "a newer run from a fork of the same branch name",
            {"CHECK_RESULT": _CANCEL},
            ([_CANCELED], [_newer(head_repository={"full_name": "a/fork"})]),
            1,
        ),
        (
            "only an older run of the branch",
            {"CHECK_RESULT": _CANCEL},
            ([_CANCELED], [_newer(id=99, head_sha="000", created_at="2026-12-18T09:59:00Z")]),
            1,
        ),
        (
            "in the template, the push of the same commit",
            {"CHECK_RESULT": _CANCEL},
            ([_CANCELED], [_newer(event="push", head_sha="aaa")]),
            1,
        ),
        (
            "in a project, the push of the same commit",
            {"CHECK_RESULT": _CANCEL, "TEMPLATE": "false"},
            ([_CANCELED], [_newer(event="push", head_sha="aaa")]),
            0,
        ),
        (
            "in a project, the push of the next commit",
            {"CHECK_RESULT": _CANCEL, "TEMPLATE": "false"},
            ([_CANCELED], [_newer(event="push")]),
            0,
        ),
        (
            "in a project, a newer run of the same event and commit",
            {"CHECK_RESULT": _CANCEL, "TEMPLATE": "false"},
            ([_CANCELED], [_newer(head_sha="aaa")]),
            1,
        ),
        (
            "canceled on main, where no run cancels another",
            {"CHECK_RESULT": _CANCEL, "REF": "refs/heads/main"},
            ([_CANCELED], [_newer()]),
            1,
        ),
        (
            "canceled on a tag",
            {"CHECK_RESULT": _CANCEL, "REF": "refs/tags/v1.3.0"},
            ([_CANCELED], [_newer()]),
            1,
        ),
        ("a push in the template that runs nothing", {"RUN": "false"}, ([], []), 0),
        (
            "a plan that named no answer",
            {
                "RUN": "",
                "PREPARE_RESULT": "skipped",
                "CHECK_RESULT": "skipped",
                "MUTATION_RESULT": "skipped",
            },
            ([], []),
            1,
        ),
    ],
)
def test_the_status_is_green_only_for_a_run_that_proved_its_commit(
    tmp_path: Path,
    case: str,
    results: dict[str, str],
    github: tuple[list[dict[str, object]], list[object]],
    code: int,
) -> None:
    """REL-06: the required `CI status`; a canceled run counts only when a newer one replaced it.

    `github` holds the jobs of the run and the runs of its branch, as `gh` gives them.
    """
    assert _status(tmp_path, results, *github) == code, case


@pytest.mark.parametrize(
    ("case", "run", "newer", "code"),
    [
        (
            "in a project, a push canceled by the pull request of its commit",
            {"event": "push"},
            _newer(event="pull_request", head_sha="aaa"),
            0,
        ),
        (
            "started again, and canceled by a run that was there before",
            {"run_attempt": 2, "run_started_at": "2026-12-18T10:04:30Z"},
            _newer(),
            1,
        ),
        (
            "started again, and canceled by a run that came after",
            {"run_attempt": 2, "run_started_at": "2026-12-18T10:04:30Z"},
            _newer(event="push", created_at="2026-12-18T10:04:40Z"),
            0,
        ),
        (
            "started again, and GitHub names no time it started",
            {"run_attempt": 2, "run_started_at": None},
            _newer(event="push", created_at="2026-12-18T10:04:40Z"),
            1,
        ),
        (
            "from a deleted fork, beside another deleted fork",
            {"head_repository": None},
            _newer(head_repository=None),
            1,
        ),
    ],
)
def test_a_project_s_canceled_run_counts_as_replaced_only_by_a_run_of_its_group(
    tmp_path: Path, case: str, run: dict[str, object], newer: dict[str, object], code: int
) -> None:
    """REL-06: in a project a push and the pull request of its branch share one group."""
    results = {"CHECK_RESULT": _CANCEL, "TEMPLATE": "false"}
    jobs: list[dict[str, object]] = [_CANCELED]
    assert _status(tmp_path, results, jobs, [newer], {**_RUN, **run}) == code, case


@pytest.mark.parametrize(
    ("head_ref", "package", "arches", "parts"),
    [
        ("fix-x", "light", ["x86_64", "aarch64"], list(_SHORT)),
        (
            "release-1.3.0",
            "complete",
            ["x86_64", "aarch64"],
            [
                "image heavy serial",
                "checks unit integration pruned-1/3",
                "pruned-2/3 pruned-3/3",
            ],
        ),
    ],
)
def test_a_pull_request_to_the_template_is_short_and_its_release_runs_everything(
    tmp_path: Path, head_ref: str, package: str, arches: list[str], parts: list[str]
) -> None:
    """MAINTAINING.md: at most 10 minutes for a pull request, 60 for the release pull request."""
    plan = _plan(
        tmp_path,
        template=True,
        event="pull_request",
        ref="refs/pull/7/merge",
        head_ref=head_ref,
        head_repo=REPO,
    )
    assert plan["package"] == package
    matrix = json.loads(plan["check_matrix" if parts[0] == "static" else "full_matrix"])
    # Every test on both architectures and in every variant; only the template has pruned copies.
    assert _jobs(matrix) == [
        (arch, variant, job)
        for arch in arches
        for variant in ("", "lagoon")
        for part in parts
        if (job := re.sub(r" ?pruned-\d/\d", "", part) if variant else part)
    ]
    if plan["mutation_all"] == "true":
        # GitHub runs 20 jobs at once: with more, one would wait, and the run take far longer.
        assert len(matrix) + len(json.loads(plan["mutation_matrix"])) == 20


def test_a_merge_to_the_template_checks_everything_on_both_architectures(tmp_path: Path) -> None:
    """MAINTAINING.md: a push to main after a merge, at most 30 minutes, no mutation testing."""
    plan = _plan(tmp_path, template=True, event="push", ref="refs/heads/main")
    assert (plan["run"], plan["mode"], plan["package"], plan["mutation_enabled"]) == (
        "true",
        "check",
        "complete",
        "false",
    )
    matrix = json.loads(plan["check_matrix"])
    jobs = [
        ("", "image-run image-serve"),
        ("", "image-gateways static audits unit-1/1"),
        ("", "int-1/1 heavy-1/1"),
        ("", "serial pruned-1/5"),
        ("", "pruned-2/5 pruned-3/5"),
        ("", "pruned-4/5 pruned-5/5"),
        ("lagoon", "image-run image-serve"),
        ("lagoon", "image-gateways unit-1/1"),
        ("lagoon", "int-1/1 heavy-1/1"),
        ("lagoon", "static serial"),
    ]
    # Every test on both architectures, in the 20 jobs GitHub runs at once.
    assert _jobs(matrix) == [(arch, *job) for arch in ("x86_64", "aarch64") for job in jobs]
    assert len(matrix) == 20
    build_step = _step("check", "Build runtime image from cache")
    assert build_step["if"] == "contains(matrix.part, 'image') || matrix.part == 'whole'"
    check_job = yaml.safe_load(CI.read_text(encoding="utf-8"))["jobs"]["check"]
    assert "&& 10 || 30" in check_job["timeout-minutes"]


@pytest.mark.parametrize(
    ("changed", "folder", "other"),
    [
        ("{folder}/src/app/a.py variants/confirmed.json", True, False),
        ("{other}/src/app/a.py variants/confirmed.json", False, True),
        ("{folder}/a.py {other}/a.py", True, True),
        ("{other}/src/app/a.py src/app/shared.py", True, True),
        ("", True, True),  # GitHub names no file: nothing is known, so everything runs
    ],
)
def test_the_ci_checks_the_variants_a_change_reaches(
    tmp_path: Path, changed: str, folder: bool, other: bool
) -> None:
    """The tests of the template read every variant, so they run in each case."""
    own = {"folder": f"variants/{_VARIANTS[0]}", "other": f"variants/{_VARIANTS[1]}"}
    changed = changed.format(**own)
    pull = {"event": "pull_request", "ref": "refs/pull/7/merge", "head_ref": "x", "head_repo": REPO}
    for number, case in enumerate((pull, {"event": "push", "ref": "refs/heads/main"})):
        place = tmp_path / str(number)
        place.mkdir()
        plan = _plan(place, template=True, changed=changed, **case)
        jobs = _jobs(json.loads(plan["check_matrix"]))
        assert ("lagoon" in {variant for _, variant, _ in jobs}) is other
        parts = {part for _, variant, job in jobs if not variant for part in job.split()}
        assert {"static", "unit-1/1" if number else "unit-1/2"} <= parts
        if number:
            assert ("image-run" in parts) is folder


def test_the_ci_checks_every_variant_on_main_without_a_green_run_before(tmp_path: Path) -> None:
    """What a failed or replaced run left unchecked never passes with the next push."""
    changed = f"variants/{_VARIANTS[0]}/src/app/a.py"
    push = {"event": "push", "ref": "refs/heads/main"}
    plan = _plan(tmp_path, template=True, changed=changed, green="", **push)
    jobs = _jobs(json.loads(plan["check_matrix"]))
    assert "lagoon" in {variant for _, variant, _ in jobs}


@pytest.mark.skipif(prune.is_settled(ROOT), reason="the template with its variants")
def test_a_job_of_a_variant_settles_its_checkout_before_it_builds_and_tests() -> None:
    assert prune.FIRST_VARIANT == workflow.FOLDER_VARIANT
    for job in ("check", "full"):
        steps = yaml.safe_load(CI.read_text(encoding="utf-8"))["jobs"][job]["steps"]
        names = [step["name"] for step in steps]
        settle = names.index("Settle the checkout on the variant of this job")
        assert names.index("Load dev image from cache") < settle
        assert settle < names.index("Build runtime image from cache")
        assert "in_variant.py" in steps[settle]["run"]
        assert "--here" in steps[settle]["run"]
        assert steps[settle]["if"] == "matrix.variant != ''"
