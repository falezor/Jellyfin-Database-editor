"""Conservative Jellyfin database repairs. Caller owns the transaction."""
from collections import Counter, defaultdict
import hashlib
import re

PLACEHOLDER = "00000000-0000-0000-0000-000000000001"
SYSTEM_ROW = {
    "Id": PLACEHOLDER, "Type": "PLACEHOLDER",
    "Name": "This is a placeholder item for UserData that has been detached from its original item",
    "IsFolder": 0, "IsInMixedFolder": 0, "IsLocked": 0, "IsMovie": 0,
    "IsRepeat": 0, "IsSeries": 0, "IsVirtualItem": 0,
}


def _columns(db, table):
    return {r[1] for r in db.execute(f'PRAGMA table_info("{table}")')}


def _matches(db, groups):
    """Match complete key triplets only. Never merge histories or infer a title."""
    if not groups or not {"SeriesId", "ParentIndexNumber", "IndexNumber"} <= _columns(db, "BaseItems"):
        return []
    if not {"ItemId", "ProviderId", "ProviderValue"} <= _columns(db, "BaseItemProviders"):
        return []
    index = defaultdict(set)
    for uid, season, number, imdb, tvdb in db.execute("""
        SELECT e.Id,e.ParentIndexNumber,e.IndexNumber,i.ProviderValue,t.ProviderValue
        FROM BaseItems e JOIN BaseItems s ON s.Id=e.SeriesId
        JOIN BaseItemProviders i ON i.ItemId=s.Id AND i.ProviderId='Imdb'
        JOIN BaseItemProviders t ON t.ItemId=s.Id AND t.ProviderId='Tvdb'
        WHERE e.Type='MediaBrowser.Controller.Entities.TV.Episode'
          AND s.Type='MediaBrowser.Controller.Entities.TV.Series'"""):
        if (type(season) is int and type(number) is int and 0 <= season <= 999 and 0 < number <= 999
                and re.fullmatch(r"tt[0-9]+", str(imdb)) and re.fullmatch(r"[0-9]+", str(tvdb))):
            suffix = f"{season:03d}{number:03d}"
            index[frozenset((imdb + suffix, str(tvdb) + suffix))].add(uid)
    pending = defaultdict(list)
    for (old, user), rows in groups.items():
        keys = {r[0] for r in rows}
        if len(rows) != 3 or old.lower() not in keys or len({r[1:] for r in rows}) != 1:
            continue
        targets = index.get(frozenset(keys - {old.lower()}), ())
        if len(targets) == 1:
            pending[next(iter(targets)), user].append(old)
    moves = []
    for (target, user), sources in pending.items():
        if len(sources) != 1 or db.execute(
                "SELECT 1 FROM UserData WHERE ItemId=? AND UserId=?", (target, user)).fetchone():
            continue
        moves.append((sources[0], user, target))
    return sorted(moves)


def _inspect(db):
    violations = Counter(map(tuple, db.execute("PRAGMA foreign_key_check")))
    base = _columns(db, "BaseItems")
    user = _columns(db, "UserData")
    linked = any(r[2:5] == ("BaseItems", "ItemId", "Id")
                 for r in db.execute("PRAGMA foreign_key_list(UserData)"))
    supported = (linked and SYSTEM_ROW.keys() <= base and
                 {"ItemId", "UserId", "CustomDataKey", "RetentionDate"} <= user and
                 not db.execute("SELECT 1 FROM sqlite_master WHERE type='trigger'").fetchone())
    state = "unsupported"
    groups = defaultdict(list)
    digest = hashlib.sha256()
    if supported:
        row = db.execute("SELECT Type FROM BaseItems WHERE Id=?", (PLACEHOLDER,)).fetchone()
        other = db.execute("SELECT 1 FROM BaseItems WHERE Type='PLACEHOLDER' AND Id<>?",
                           (PLACEHOLDER,)).fetchone()
        state = "conflict" if other or (row and row[0] != "PLACEHOLDER") else (
            "present" if row else "missing")
        if state != "conflict":
            # Never purge detached history that belongs to the missing system row.
            cursor = db.execute("""SELECT u.ItemId,u.UserId,u.CustomDataKey,u.*
                FROM UserData u LEFT JOIN BaseItems b ON b.Id=u.ItemId
                WHERE b.Id IS NULL AND u.ItemId IS NOT NULL AND u.ItemId<>?
                ORDER BY u.ItemId,u.UserId,u.CustomDataKey""", (PLACEHOLDER,))
            fields = [d[0] for d in cursor.description[3:]]
            keep = [i for i, name in enumerate(fields) if name not in ("ItemId","UserId","CustomDataKey")]
            for row in cursor:
                old, uid, key = row[:3]
                if not all(isinstance(s, str) for s in (old, uid, key)):
                    raise ValueError("Invalid UserData key")
                digest.update(repr(tuple(row)).encode())
                groups[old, uid].append((key, *(row[3+i] for i in keep)))
    if groups:
        # GUIDs can refer to an existing item with different casing. Never discard those rows.
        missing = {old.lower() for old, _ in groups}
        if any(row[0] in missing for row in db.execute("SELECT lower(Id) FROM BaseItems")):
            state = "conflict"
    moves = _matches(db, groups)
    count = sum(map(len, groups.values()))
    report = dict(state=state, violations=sum(violations.values()), orphans=count,
                  items=len({k[0] for k in groups}), users=len({k[1] for k in groups}),
                  recoverable=3*len(moves))
    digest.update(repr((report, moves)).encode())
    report["digest"] = digest.hexdigest()
    return report, moves, violations


def inspect_repair(db):
    return _inspect(db)[0]


def validate_plan(plan):
    if (not isinstance(plan, dict) or set(plan) != {"digest", "placeholder", "mode", "total"}
            or type(plan["placeholder"]) is not bool or plan["mode"] not in ("none","purge","recover")
            or type(plan["total"]) is not int or plan["total"] <= 0
            or not isinstance(plan["digest"], str) or not re.fullmatch("[a-f0-9]{64}", plan["digest"])):
        raise ValueError("Invalid repair plan")


def apply_repair(db, plan):
    validate_plan(plan)
    if not db.in_transaction:
        raise ValueError("Repair requires a transaction")
    report, moves, before = _inspect(db)
    mode = plan["mode"]
    count = {"purge": report["orphans"], "recover": report["recoverable"], "none": 0}[mode]
    if (report["digest"] != plan["digest"] or report["state"] not in ("missing", "present")
            or (plan["placeholder"] and report["state"] != "missing")
            or count + int(plan["placeholder"]) != plan["total"]):
        raise ValueError("repairConflict")
    initial = db.total_changes
    if plan["placeholder"]:
        db.execute("INSERT INTO BaseItems (" + ",".join(SYSTEM_ROW) + ") VALUES (" +
                   ",".join("?" * len(SYSTEM_ROW)) + ")", tuple(SYSTEM_ROW.values()))
    if mode == "purge":
        db.execute("""DELETE FROM UserData WHERE ItemId<>? AND NOT EXISTS
                      (SELECT 1 FROM BaseItems WHERE Id=UserData.ItemId)""", (PLACEHOLDER,))
    if mode == "recover":
        for old, user, target in moves:
            db.execute("""UPDATE UserData SET ItemId=?,
                          CustomDataKey=CASE WHEN CustomDataKey=? THEN ? ELSE CustomDataKey END
                          WHERE ItemId=? AND UserId=?""", (target, old.lower(), target.lower(), old, user))
    after = Counter(map(tuple, db.execute("PRAGMA foreign_key_check")))
    if db.total_changes-initial != plan["total"] or after-before:
        raise ValueError("repairConflict")
    return sum(after.values())
