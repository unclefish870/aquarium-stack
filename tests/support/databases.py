"""The databases for the tests of their adapters, with the schema of Django's migrations.

The migrations run once per test run into template files; each test gets a copy of them, so
that a test may hold several databases, whatever file Django is set up for at the moment. Next
to each core database lies its program database (`program_beside`).
"""

import sqlite3
import tempfile
from collections.abc import Callable, Iterator, Sequence
from contextlib import closing, contextmanager
from pathlib import Path

# Any (QUA-02): the plan of Django's migrations.
from typing import Any, cast

# aquarium:without rack-cache from django.core.cache import caches
# aquarium:without rack-cache from app.platform import counting
from app.bootstrap import django_core
from app.kernel.events import Event
from app.platform import django_setup, reference
from app.platform.database import Database, reading
from app.platform.meter import Meter
from app.platform.sealed import Sealer
from conftest import ROOT

_TEMPLATE: list[Path] = []
# Seals what a person enters with an approval, as the program's job table does.
SEALER = Sealer(lambda: b"k" * 50, "job-input")
# What the job table hands to the log's mask, for the tests that do not look at it.
REGISTER = list[str]().append


def live(path: Path) -> sqlite3.Connection:
    """A connection to one of the program's databases, through the engine as the program opens
    them (DAT-11): while the program has it open, plain SQLite would miss its newest commits.

    The file must exist; close the connection after use.
    """
    return reading(path)


@contextmanager
def written(database: Database) -> Iterator[sqlite3.Connection]:
    """One write transaction of `database` as one `with`, tried once: the test writes alone.

    A `with` cannot run its block again, so it never wraps the tries (`transactions`).
    """
    attempt = next(database.transactions())
    with attempt as connection:
        yield connection
    assert attempt.conflict is None


def program_beside(core: Path) -> Path:
    """The program database that belongs to a core database in the tests."""
    if core.name == "core.sqlite":
        return core.with_name("program.sqlite")
    return core.with_name(f"{core.stem}.program.sqlite")


# Aquarium's own migrations that run code: they only fill tables, so a copy holds all they do.
_FILL_TABLES = frozenset(
    {
        "platform.0001_initial",
        "accounts.0002_roles",
        "connections.0002_connection_need",
        "schedules.0002_backup_schedule",
        "schedules.0003_schedule_preset",
    }
)

type _Apply = Callable[[str, Sequence[tuple[Any, bool]], Path], list[str]]


def _runs_code(operations: Sequence[Any]) -> bool:
    """Whether one of these steps of a migration is more than a change of the schema."""
    return any(
        type(step).__name__ in {"RunPython", "RunSQL"}
        or not type(step).__module__.startswith("django.")
        or _runs_code(getattr(step, "database_operations", ()))
        for step in operations
    )


def migrating_once(apply: _Apply, folder: Path) -> _Apply:
    """`django_setup._apply` for the tests: a new installation gets the tables of the first one.

    A program started in a test migrates its empty databases, two and a half seconds each time.
    The first start of a test run does so; its databases stay in `folder` as they are then, and
    every later start with the same migrations takes a copy. A database that holds a table is
    migrated as in the program, so an update is still one. So is every database once a project has
    a migration of its own that runs code: what it reads or does beside the tables counts in each.
    """
    kept: dict[tuple[str, ...], Path] = {}

    def applied(alias: str, plan: Sequence[tuple[Any, bool]], database: Path) -> list[str]:
        from django.db import connections, router  # noqa: PLC0415 - Django is set up

        connection = connections[alias]
        tables = set(connection.introspection.table_names()) - {"django_migrations"}
        names = [(m.app_label, f"{m.app_label}.{m.name}") for m, _ in plan]
        key = (alias, *(name for _, name in names))
        own_code = any(
            _runs_code(m.operations)
            for m, _ in plan
            if type(m).__module__.startswith("app.")  # a package's only fill its tables
            and f"{m.app_label}.{m.name}" not in _FILL_TABLES
        )
        if tables or own_code or key not in kept:
            done = apply(alias, plan, database)
            if not tables and not own_code:
                template = folder / f"{alias}-{len(kept)}.sqlite"
                with closing(sqlite3.connect(template)) as target:
                    connection.connection.backup(target)
                kept[key] = template
            return done
        connection.ensure_connection()
        with closing(sqlite3.connect(kept[key])) as source:
            source.backup(connection.connection)
        own = [name for label, name in names if router.allow_migrate(alias, label)]
        for name in own:
            django_setup.logger.info(
                Event.MIGRATION_APPLIED, extra={"database": database.name, "migration": name}
            )
        return own

    return applied


def _template() -> Path:
    """The migrated, empty core database of this test run, its program database beside it."""
    if not _TEMPLATE or not _TEMPLATE[0].is_file() or not program_beside(_TEMPLATE[0]).is_file():
        _TEMPLATE.clear()
        folder = Path(tempfile.mkdtemp(prefix="core-schema-"))
        database = folder / "core.sqlite"
        django_setup.setup(_settings(database))
        django_setup.migrate(folder / "locks" / "migrate.lock", None)
        # The shipped reference database is no file of Git (DAT-09): a fresh checkout, like the
        # CI's, has none until something builds it, and no test may count on another one having
        # run first (QUA-09). The build replaces the file in one step, so workers that do it at
        # the same time never see half of it.
        reference.refresh(ROOT / "reference" / "seed", ROOT / "reference" / "reference.sqlite")
        from django.db import connections  # noqa: PLC0415 - set up above

        connections.close_all()
        _TEMPLATE.append(database)
    return _TEMPLATE[0]


def set_up() -> None:
    """Sets Django up as the program does, unless it is set up already.

    For a test of code that otherwise sets up a Django of its own when it is the first to need
    one, such as the build of the reference database in the image: that one would stay for every
    test after it in the same process, whatever the order of the tests.
    """
    _template()


def reference_database() -> Path:
    """The shipped reference database, built from its seed when a fresh checkout has none."""
    path = ROOT / "reference" / "reference.sqlite"
    set_up()
    if not path.is_file():
        reference.refresh(ROOT / "reference" / "seed", path)
    return path


def schema_copy(path: Path) -> Path:
    """Writes an empty core database with every table of this version to `path`.

    The program database goes beside it, empty with its tables too.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    template = _template()
    for source, target in ((template, path), (program_beside(template), program_beside(path))):
        with closing(sqlite3.connect(source)) as reading, closing(sqlite3.connect(target)) as copy:
            reading.backup(copy)
    return path


def core_database(
    path: Path,
    locks: Path | None = None,
    waits: Meter | None = None,
    reference_file: Path | None = None,
) -> Database:
    """The core database at `path` and its program database, with the schema.

    Django is set up for it, so that the adapters on the ORM use it too; the next call moves
    Django to its own file. `reference_file` takes the place of the shipped reference database.
    """
    schema_copy(path)
    django_setup.setup(_settings(path, waits, reference_file))
    # aquarium:without rack-cache caches["default"].clear()  # it lives in the test's process
    # aquarium:without rack-cache counting.cache().clear()
    return Database(path, locks or path.parent, waits=waits)


def empty_database(path: Path) -> None:
    """Sets Django up for a database without tables, where every query fails."""
    path.parent.mkdir(parents=True, exist_ok=True)
    django_setup.setup(_settings(path))


def _settings(
    database: Path, waits: Meter | None = None, reference_file: Path | None = None
) -> dict[str, object]:
    """As the program sets Django up, with the shipped reference database unless another."""
    reference_file = reference_file or ROOT / "reference" / "reference.sqlite"
    return django_core(database, program_beside(database), "en", waits, reference_file)


def use(path: Path) -> None:
    """Moves Django to the database at `path`, unless it is there already."""
    if not django_setup.is_set_up(path):
        django_setup.setup(_settings(path))


class _OnItsDatabase:
    """An adapter whose every call moves Django to its own database first."""

    def __init__(self, adapter: object, path: Path) -> None:
        self._adapter = adapter
        self._path = path

    def __getattr__(self, name: str) -> object:
        value = getattr(self._adapter, name)
        if not callable(value):
            return value

        def call(*arguments: object, **keywords: object) -> object:
            use(self._path)
            return value(*arguments, **keywords)

        return call


def on_its_database[T](adapter: T, path: Path) -> T:
    """The adapter, for a test that holds two databases: each call works on its own one."""
    return cast("T", _OnItsDatabase(adapter, path))
