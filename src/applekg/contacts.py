"""Contacts (AddressBook-v22.abcddb, Core Data).

``~/Library/Application Support/AddressBook/AddressBook-v22.abcddb`` plus one
database per account under ``Sources/<id>/``. The top-level file is mostly a
cache; the per-source files hold the cards.

    ZABCDRECORD          contacts and groups (Z_ENT -> Z_PRIMARYKEY: ABCDContact,
                         ABCDGroup, ...): names, organisation, job, birthday,
                         creation/modification dates, ZCONTAINERWHERECONTACTISME
    ZABCDEMAILADDRESS    ZOWNER -> record; ZADDRESS, ZLABEL
    ZABCDPHONENUMBER     ZOWNER; ZFULLNUMBER, ZLABEL
    ZABCDPOSTALADDRESS   ZOWNER; street, city, state, zip, country
    ZABCDURLADDRESS      ZOWNER; ZURL
    ZABCDRELATEDNAME     ZOWNER; ZNAME, ZLABEL (mother, partner, ...)
    ZABCDSOCIALPROFILE   ZOWNER; service, username
    Z_<n>PARENTGROUPS    group membership (Z_<n>CONTACTS, Z_<m>PARENTGROUPS1)

Labels are stored like ``_$!<Mobile>!$_``; ``label()`` cleans them.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from . import coredata
from .coredata import date
from .snapshot import open_readonly

_LABEL = re.compile(r"^_\$!<(.*)>!\$_$")


def label(v: str | None) -> str | None:
    if not v:
        return v
    m = _LABEL.match(v)
    return m.group(1) if m else v


@dataclass
class Contact:
    pk: int
    uid: str | None
    kind: str                      # person | organization
    display_name: str | None
    first_name: str | None
    middle_name: str | None
    last_name: str | None
    nickname: str | None
    organization: str | None
    department: str | None
    job_title: str | None
    birthday: datetime | None
    created: datetime | None
    modified: datetime | None
    is_me: bool
    emails: list[dict[str, Any]] = field(default_factory=list)     # {label, value}
    phones: list[dict[str, Any]] = field(default_factory=list)
    addresses: list[dict[str, Any]] = field(default_factory=list)  # {label, street, city, state, zip, country}
    urls: list[dict[str, Any]] = field(default_factory=list)
    related: list[dict[str, Any]] = field(default_factory=list)    # {label, value}
    social: list[dict[str, Any]] = field(default_factory=list)     # {service, value}
    groups: list[str] = field(default_factory=list)


def _display(first, middle, last, org, nick, is_org) -> str | None:
    if is_org and org:
        return org
    name = " ".join(p for p in (first, middle, last) if p)
    return name or org or nick


class AddressBook:
    def __init__(self, db: Path):
        self.con = open_readonly(db)
        self.tables = coredata.tables(self.con)
        self.entities = coredata.entity_names(self.con)

    def close(self) -> None:
        self.con.close()

    def __enter__(self) -> AddressBook:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def _ents(self, word: str) -> list[int]:
        return [e for e, n in self.entities.items() if word.lower() in (n or "").lower()]

    def _multi(self, table: str, cols: dict[str, str]) -> dict[int, list[dict[str, Any]]]:
        """Owner pk -> [{name: value}] for one multi-value table."""
        out: dict[int, list[dict[str, Any]]] = defaultdict(list)
        if table not in self.tables:
            return out
        wanted = ["ZOWNER", "ZORDERINGINDEX"] + list(cols)
        rows = sorted(coredata.select_existing(self.con, table, wanted),
                      key=lambda r: (r["ZOWNER"] or 0, r["ZORDERINGINDEX"] or 0))
        for r in rows:
            if r["ZOWNER"] is None:
                continue
            item = {name: (label(r[c]) if name == "label" else r[c]) for c, name in cols.items()}
            if any(v for k, v in item.items() if k != "label"):
                out[r["ZOWNER"]].append(item)
        return out

    def groups(self) -> dict[int, str]:
        """Group pk -> group name."""
        ents = self._ents("group")
        if not ents or "ZABCDRECORD" not in self.tables:
            return {}
        q = f"SELECT Z_PK, ZNAME FROM ZABCDRECORD WHERE Z_ENT IN ({','.join('?' * len(ents))})"
        return {r[0]: r[1] for r in self.con.execute(q, ents)}

    def memberships(self) -> dict[int, list[str]]:
        """Contact pk -> names of the groups it belongs to."""
        names = self.groups()
        out: dict[int, list[str]] = defaultdict(list)
        # two such tables exist (group-in-group, contact-in-group); use those with a CONTACTS column
        for t in sorted(self.tables):
            if not re.match(r"^Z_\d+PARENTGROUPS$", t):
                continue
            cols = coredata.columns(self.con, t)
            c_col = coredata.col_ending(cols, "CONTACTS")
            g_col = next((c for c in cols if "PARENTGROUPS" in c), None)
            if not (c_col and g_col):
                continue
            for c, g in self.con.execute(f'SELECT "{c_col}", "{g_col}" FROM "{t}"'):
                if g in names:
                    out[c].append(names[g])
        return out

    def contacts(self) -> Iterator[Contact]:
        if "ZABCDRECORD" not in self.tables:
            return
        ents = self._ents("contact")
        where = f"WHERE Z_ENT IN ({','.join(str(e) for e in ents)})" if ents else \
            "WHERE coalesce(ZFIRSTNAME, ZLASTNAME, ZORGANIZATION, ZNICKNAME) IS NOT NULL"
        emails = self._multi("ZABCDEMAILADDRESS", {"ZLABEL": "label", "ZADDRESS": "value"})
        phones = self._multi("ZABCDPHONENUMBER", {"ZLABEL": "label", "ZFULLNUMBER": "value"})
        addresses = self._multi("ZABCDPOSTALADDRESS", {"ZLABEL": "label", "ZSTREET": "street", "ZCITY": "city",
                                                        "ZSTATE": "state", "ZZIPCODE": "zip",
                                                        "ZCOUNTRYNAME": "country"})
        urls = self._multi("ZABCDURLADDRESS", {"ZLABEL": "label", "ZURL": "value"})
        related = self._multi("ZABCDRELATEDNAME", {"ZLABEL": "label", "ZNAME": "value"})
        social = self._multi("ZABCDSOCIALPROFILE", {"ZSERVICENAME": "service", "ZUSERNAME": "value"})
        groups = self.memberships()
        wanted = ["Z_PK", "ZUNIQUEID", "ZFIRSTNAME", "ZMIDDLENAME", "ZLASTNAME", "ZNICKNAME", "ZORGANIZATION",
                  "ZDEPARTMENT", "ZJOBTITLE", "ZBIRTHDAY", "ZCREATIONDATE", "ZMODIFICATIONDATE", "ZDISPLAYFLAGS",
                  "ZCONTAINERWHERECONTACTISME"]
        for r in coredata.select_existing(self.con, "ZABCDRECORD", wanted, where):
            is_org = bool((r["ZDISPLAYFLAGS"] or 0) & 1)
            pk = r["Z_PK"]
            yield Contact(
                pk=pk, uid=r["ZUNIQUEID"], kind="organization" if is_org else "person",
                display_name=_display(r["ZFIRSTNAME"], r["ZMIDDLENAME"], r["ZLASTNAME"], r["ZORGANIZATION"],
                                      r["ZNICKNAME"], is_org),
                first_name=r["ZFIRSTNAME"], middle_name=r["ZMIDDLENAME"], last_name=r["ZLASTNAME"],
                nickname=r["ZNICKNAME"], organization=r["ZORGANIZATION"], department=r["ZDEPARTMENT"],
                job_title=r["ZJOBTITLE"], birthday=date(r["ZBIRTHDAY"]), created=date(r["ZCREATIONDATE"]),
                modified=date(r["ZMODIFICATIONDATE"]), is_me=r["ZCONTAINERWHERECONTACTISME"] is not None,
                emails=emails.get(pk, []), phones=phones.get(pk, []), addresses=addresses.get(pk, []),
                urls=urls.get(pk, []), related=related.get(pk, []), social=social.get(pk, []),
                groups=groups.get(pk, []),
            )
