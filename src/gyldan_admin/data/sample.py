"""A small library catalog to explore, and a simulator that keeps it moving.

    gyldan-admin-sample DIR             create the sample catalog in DIR
    gyldan-admin-sample DIR --simulate  also keep committing loans and returns

The simulator is the "application reproducing a problem" from the Workbench
design: run it in another process and watch queries update in the tool.
"""

from __future__ import annotations

import argparse
import random
import sys
import time
from pathlib import Path

import gyldan_shared as shared
from gyldan_core import PropertyType as T
from gyldan_core import PropertyValue as V

DATABASE = "library"

BORROWERS = [
    ("Ada Okafor", "ada@example.org", 2019), ("Bram Castell", "bram@example.org", 2021),
    ("Chidi Ferreira", "chidi@example.org", 2018), ("Dana Whitlock", "dana@example.org", 2023),
    ("Emre Solberg", "emre@example.org", 2020), ("Farah Lindqvist", "farah@example.org", 2022),
    ("Goran Achebe", "goran@example.org", 2017), ("Hana Moreau", "hana@example.org", 2024),
]
BOOKS = [
    ("Dune", "Frank Herbert", 1965), ("The Left Hand of Darkness", "Ursula K. Le Guin", 1969),
    ("Kindred", "Octavia E. Butler", 1979), ("Solaris", "Stanisław Lem", 1961),
    ("The Dispossessed", "Ursula K. Le Guin", 1974), ("Neuromancer", "William Gibson", 1984),
    ("Parable of the Sower", "Octavia E. Butler", 1993), ("Roadside Picnic", "A. & B. Strugatsky", 1972),
    ("A Memory Called Empire", "Arkady Martine", 2019), ("Piranesi", "Susanna Clarke", 2020),
]
CONDITIONS = ("new", "good", "worn")


def _string(text: str) -> V:
    return V(text, T.STRING)


def _number(value: int | float) -> V:
    return V(value, T.NUMBER)


def _ref(identity: str | None) -> V:
    return V(identity, T.CONCEPT_INSTANCE)


def _define(handle, name: str, properties: list[tuple]) -> str:
    """Define a concept. Each property is (name, type, required[, target|shape])."""
    concept = handle.get_instance(handle.get_concept("concept").get_concept_builder(name).build())
    for prop_name, prop_type, required, *rest in properties:
        definition = handle.get_instance(concept.define_property(prop_name, prop_type, required))
        for extra in rest:
            if extra == "map":
                definition.set_property("shape", _string("map"))
            else:
                definition.set_property("target_concept", _ref(extra))
    return concept.get_instance_id()


def _create(handle, concept_id: str, **values: V) -> str:
    identity = handle.get_instance(concept_id).create_instance()
    record = handle.get_instance(identity)
    for name, value in values.items():
        record.set_property(name, value)
    return identity


def create_sample(directory: Path, *, seed: int = 7) -> tuple[str, tuple]:
    """Create the library database and return its id and creation warnings."""
    directory.mkdir(parents=True, exist_ok=True)
    catalog = shared.Catalog(directory)
    database = catalog.create(DATABASE, directory_durability="allow_best_effort")
    rng = random.Random(seed)
    try:
        handle = database.get_handle("main")
        with handle.transaction():
            borrower = _define(handle, "Borrower", [
                ("name", T.STRING, True), ("email", T.STRING, False),
                ("member_since", T.NUMBER, False), ("active", T.BOOLEAN, False),
                ("contacts", T.STRING, False, "map"),
            ])
            book = _define(handle, "Book", [
                ("title", T.STRING, True), ("author", T.STRING, False), ("year", T.NUMBER, False),
            ])
            copy = _define(handle, "Copy", [
                ("barcode", T.STRING, True), ("condition", T.STRING, False), ("shelf", T.STRING, False),
            ])
            handle.get_instance(handle.get_instance(copy).define_property("book", T.CONCEPT_INSTANCE, False)) \
                .set_property("target_concept", _ref(book))
            loan = _define(handle, "Loan", [
                ("status", T.STRING, True), ("due_day", T.NUMBER, False),
                ("returned_day", T.NUMBER, False), ("note", T.STRING, False),
            ])
            for prop_name, target in (("borrower", borrower), ("copy", copy)):
                handle.get_instance(handle.get_instance(loan).define_property(prop_name, T.CONCEPT_INSTANCE, False)) \
                    .set_property("target_concept", _ref(target))
        with handle.transaction():
            borrowers = []
            for name, email, since in BORROWERS:
                identity = _create(handle, borrower, name=_string(name), email=_string(email),
                                   member_since=_number(since), active=V(True, T.BOOLEAN))
                record = handle.get_instance(identity)
                record.set_keyed_property("contacts", "email", _string(email))
                record.set_keyed_property("contacts", "phone", _string(f"+61 4{rng.randrange(10**8):08d}"))
                borrowers.append(identity)
            copies = []
            for index, (title, author, year) in enumerate(BOOKS):
                book_id = _create(handle, book, title=_string(title), author=_string(author), year=_number(year))
                for number in range(1 + index % 2):
                    copies.append(_create(
                        handle, copy, barcode=_string(f"LIB-{index + 1:03d}-{number + 1}"),
                        condition=_string(rng.choice(CONDITIONS)),
                        shelf=_string(f"{chr(65 + index % 5)}{1 + index % 7}"), book=_ref(book_id),
                    ))
            today = 100
            for copy_id in rng.sample(copies, 6):
                due = today + rng.randrange(-9, 14)
                _create(handle, loan, status=_string("overdue" if due < today else "open"),
                        due_day=_number(due),
                        borrower=_ref(rng.choice(borrowers)), copy=_ref(copy_id))
            # A returned loan whose borrower reference was cleared: a targetless reference.
            _create(handle, loan, status=_string("returned"), due_day=_number(today - 20),
                    returned_day=_number(today - 22), borrower=_ref(None), copy=_ref(copies[0]),
                    note=_string("borrower record merged"))
        add_handles(handle)
        return database.database_id(), tuple(database.creation_warnings)
    finally:
        database.close()


def add_handles(main) -> tuple[str, ...]:
    """Give ``main`` a small handle tree: a what-if branch with its own commit and two more."""
    from gyldan_core import HandleEnum

    branch = main.create_handle(HandleEnum.COW)
    loan = branch.get_concept("Loan").get_instance_id()
    with branch.transaction():
        for record in branch.instances_of(loan):
            if record.get_property_or("status").value == "overdue":
                record.set_property("note", _string("what-if: waive the fine"))
    overlay = main.create_handle(HandleEnum.OVERLAY)
    nested = branch.create_handle(HandleEnum.COW)
    return branch.get_id(), overlay.get_id(), nested.get_id()


def simulate(directory: Path, *, interval: float = 2.0, seed: int | None = None) -> None:
    """Commit one small library event per interval until interrupted."""
    rng = random.Random(seed)
    catalog = shared.Catalog(directory)
    info = next(item for item in catalog.databases() if item.name == DATABASE)
    database = catalog.open(database_id=info.database_id)
    try:
        handle = database.get_handle("main")
        ids = {name: handle.get_concept(name).get_instance_id() for name in ("Borrower", "Copy", "Loan")}
        day = 100
        while True:
            day += 1
            loans = [item for item in handle.instances_of(ids["Loan"])]
            active = [item for item in loans if item.get_property_or("status").value != "returned"]
            roll = rng.random()
            with handle.transaction():
                if active and roll < 0.4:
                    record = rng.choice(active)
                    record.set_property("status", _string("returned"))
                    record.set_property("returned_day", _number(day))
                    event = f"returned loan {record.get_instance_id()[:8]}"
                elif active and roll < 0.6:
                    record = rng.choice(active)
                    record.set_property("status", _string("overdue"))
                    event = f"loan {record.get_instance_id()[:8]} is overdue"
                else:
                    borrowers = [item.get_instance_id() for item in handle.instances_of(ids["Borrower"])]
                    copies = [item.get_instance_id() for item in handle.instances_of(ids["Copy"])]
                    identity = _create(handle, ids["Loan"], status=_string("open"),
                                       due_day=_number(day + 14),
                                       borrower=_ref(rng.choice(borrowers)), copy=_ref(rng.choice(copies)))
                    event = f"opened loan {identity[:8]}"
            print(f"day {day}: {event}", flush=True)
            time.sleep(interval)
    except KeyboardInterrupt:
        pass
    finally:
        database.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="gyldan-admin-sample", description=__doc__.splitlines()[0])
    parser.add_argument("directory", type=Path)
    parser.add_argument("--simulate", action="store_true", help="keep committing loans and returns")
    parser.add_argument("--handles", action="store_true", help="add child handles to an existing sample")
    parser.add_argument("--interval", type=float, default=2.0, help="seconds between simulated commits")
    args = parser.parse_args(argv)
    directory = args.directory.resolve()
    existing = [item for item in shared.Catalog(directory).databases()] if directory.exists() else []
    if not any(item.name == DATABASE for item in existing):
        identity, warnings = create_sample(directory)
        print(f"created {DATABASE} ({identity}) in {directory}")
        for warning in warnings:
            print(f"warning: {warning.message}")
    else:
        print(f"{DATABASE} already exists in {directory}")
        if args.handles:
            info = next(item for item in existing if item.name == DATABASE)
            database = shared.Catalog(directory).open(database_id=info.database_id)
            try:
                main_handle = database.get_handle("main")
                if len(list(main_handle.iterator())) > 1:
                    print("it already has child handles")
                else:
                    print("added handles " + ", ".join(identity[:8] for identity in add_handles(main_handle)))
            finally:
                database.close()
    if args.simulate:
        simulate(directory, interval=args.interval)
    return 0


if __name__ == "__main__":
    sys.exit(main())
