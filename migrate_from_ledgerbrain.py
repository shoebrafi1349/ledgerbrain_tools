r"""
migrate_from_ledgerbrain.py -- copy the Daily Reco tables out of LedgerBrain's
database into LedgerBrain Tools' own database.

    python migrate_from_ledgerbrain.py --src C:\ledgerbrain\accounting_review.db --dest C:\lbtools\lb_tools.db

Tables copied (ids preserved, idempotent: rows whose id already exists in the
destination are skipped, so it is safe to re-run):
    mis_report_runs, mis_report_files (workbook BLOBs travel with their rows),
    mis_job_exceptions, mis_report_recipients

These four are the only tables the Daily Reco module owns (the module has no
files on disk: workbooks are BLOBs in mis_report_files).

The source is opened READ-ONLY (sqlite URI mode=ro) and is never modified.

Run it BEFORE the first start of LedgerBrain Tools. A first start seeds the
recipients table with the default distribution lists; mixing those rows with
the real ones would collide on ids, so if the destination was already seeded
the recipients table is left untouched unless you pass
--replace-seeded-recipients (which deletes the destination's recipients and
copies LedgerBrain's instead).
"""
import argparse
import os
import sqlite3
import sys
from pathlib import Path

# Tables in dependency order (files reference runs by run_id).
TABLES = ["mis_report_runs", "mis_report_files", "mis_job_exceptions", "mis_report_recipients"]
SEED_KEY = "mis_report_recipients_seed_20260731"


def _count(conn, table):
    try:
        return conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
    except sqlite3.Error:
        return None


def _cols(conn, table):
    return [r[1] for r in conn.execute(f'PRAGMA table_info("{table}")').fetchall()]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--src", required=True, help="LedgerBrain SQLite DB (opened read-only)")
    ap.add_argument("--dest", required=True, help="LedgerBrain Tools SQLite DB (created if missing)")
    ap.add_argument("--replace-seeded-recipients", action="store_true",
                    help="if the destination already holds the seeded default recipients, delete them and copy LedgerBrain's")
    args = ap.parse_args(argv)

    src_path = Path(args.src).resolve()
    if not src_path.is_file():
        print(f"source database not found: {src_path}", file=sys.stderr)
        return 2

    # lb_tools reads its settings at import time. Point it at the destination;
    # the secret is not used by this script (placeholder only to satisfy the
    # fail-closed check in lb_tools/config.py).
    os.environ["LB_TOOLS_DB"] = str(Path(args.dest).resolve())
    os.environ.setdefault("REVIEW_SECRET_KEY", "migration-script-placeholder")
    from lb_tools.db import init_db, engine

    # Build the final schema (no seed: the real recipients come from LedgerBrain).
    init_db(seed=False)
    engine.dispose()

    src = sqlite3.connect(src_path.as_uri() + "?mode=ro", uri=True, timeout=30)
    dest = sqlite3.connect(str(Path(args.dest).resolve()), timeout=30)
    dest.execute("PRAGMA journal_mode=WAL")
    dest.execute("PRAGMA foreign_keys=ON")

    seeded = dest.execute("SELECT 1 FROM applied_data_migrations WHERE key=?", (SEED_KEY,)).fetchone()
    results, rc = [], 0

    for table in TABLES:
        src_n = _count(src, table)
        if src_n is None:
            print(f"[{table}] not present in source, skipped")
            continue
        before = _count(dest, table)

        def _sig(conn):
            return {tuple(r) for r in conn.execute(
                "SELECT id, report_kind, role, email FROM mis_report_recipients")}

        # Destination rows that are not simply earlier copies of LedgerBrain's
        # rows can only be the default seed (or hand edits): refuse to mix them.
        if (table == "mis_report_recipients" and seeded and before
                and not _sig(dest) <= _sig(src)):
            if args.replace_seeded_recipients:
                dest.execute("DELETE FROM mis_report_recipients")
                dest.commit()
                before = 0
                print("[mis_report_recipients] destination seed rows deleted (--replace-seeded-recipients)")
            else:
                print("[mis_report_recipients] destination already holds seeded default recipients; "
                      "NOT copying (re-run with --replace-seeded-recipients to use LedgerBrain's list)")
                results.append((table, src_n, before, 0, 0, 0, _count(dest, table)))
                continue

        cols = [c for c in _cols(src, table) if c in set(_cols(dest, table))]
        col_sql = ", ".join(f'"{c}"' for c in cols)
        marks = ", ".join("?" for _ in cols)
        existing = {r[0] for r in dest.execute(f'SELECT id FROM "{table}"')}
        id_idx = cols.index("id")

        copied = skipped = failed = 0
        cur = src.execute(f'SELECT {col_sql} FROM "{table}" ORDER BY id')
        while True:
            batch = cur.fetchmany(50)   # small batches: mis_report_files rows hold whole workbooks
            if not batch:
                break
            for row in batch:
                if row[id_idx] in existing:
                    skipped += 1
                    continue
                try:
                    dest.execute(f'INSERT INTO "{table}" ({col_sql}) VALUES ({marks})', row)
                    copied += 1
                except sqlite3.Error as exc:
                    failed += 1
                    print(f"[{table}] id={row[id_idx]} not copied: {exc}")
            dest.commit()
        results.append((table, src_n, before, copied, skipped, failed, _count(dest, table)))

    if any(r[0] == "mis_report_recipients" and r[1] for r in results):
        # The recipients now come from LedgerBrain: make sure a later app start
        # does not re-seed the defaults on top of them.
        dest.execute("INSERT OR IGNORE INTO applied_data_migrations (key) VALUES (?)", (SEED_KEY,))
        dest.commit()

    # BLOB integrity check on the workbooks.
    s_bytes = src.execute("SELECT COALESCE(SUM(LENGTH(content)),0) FROM mis_report_files").fetchone()[0] \
        if _count(src, "mis_report_files") is not None else 0
    d_bytes = dest.execute("SELECT COALESCE(SUM(LENGTH(content)),0) FROM mis_report_files").fetchone()[0]

    print()
    print(f"{'table':26} {'source':>8} {'dest before':>12} {'copied':>8} {'skipped':>8} {'failed':>7} {'dest after':>11}")
    for t, sn, b, c, sk, f, a in results:
        print(f"{t:26} {sn:>8} {b:>12} {c:>8} {sk:>8} {f:>7} {a:>11}")
        if f or (a is not None and a < sn):
            rc = 1
    print(f"\nworkbook BLOB bytes: source={s_bytes} dest={d_bytes}"
          + ("  (match)" if s_bytes == d_bytes else "  (DIFFER -- check failures above)"))
    if s_bytes != d_bytes:
        rc = 1
    src.close()
    dest.close()
    return rc


if __name__ == "__main__":
    sys.exit(main())
