"""interactionC.db (CoreDuet People): who you communicate with, through which app.

Found at ``/private/var/db/CoreDuet/People/interactionC.db`` (system group;
also ``~/Library/Application Support/Knowledge`` on older systems).

    ZINTERACTIONS   one communication event: app, direction, mechanism, times,
                    sender (-> ZCONTACTS), recipients (link table), account
    ZCONTACTS       a handle seen in interactions with send/receive counts and
                    first/last dates; ZPERSONID links to Contacts
    Z_<n>INTERACTIONRECIPIENT   interactions <-> recipient contacts
    ZKEYWORDS / Z_<n>KEYWORDS   keywords attached to interactions
    ZATTACHMENT     shared attachments (empty on this Mac)

Direction: 0 incoming, 1 outgoing (2 unknown). Mechanism is an enum
(0 unspecified, ...); values are left numeric.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from . import coredata
from .coredata import date
from .snapshot import open_readonly

DIRECTION = {0: "incoming", 1: "outgoing"}


@dataclass
class Interaction:
    pk: int
    uuid: str | None
    bundle_id: str | None
    target_bundle_id: str | None
    direction: int | None
    mechanism: int | None
    is_response: bool | None
    start: datetime | None
    end: datetime | None
    created: datetime | None
    updated: datetime | None
    account: str | None
    domain_identifier: str | None
    derived_intent_identifier: str | None
    group_name: str | None
    content_url: str | None
    location_uuid: str | None
    sender_pk: int | None
    recipient_count: int | None
    recipient_pks: list[int]
    keywords: list[str]


@dataclass
class Contact:
    pk: int
    identifier: str | None
    custom_identifier: str | None
    display_name: str | None
    person_id: str | None
    person_id_type: int | None
    type: int | None
    display_type: int | None
    incoming_sender_count: int | None
    incoming_recipient_count: int | None
    outgoing_recipient_count: int | None
    created: datetime | None
    first_incoming_sender: datetime | None
    first_incoming_recipient: datetime | None
    first_outgoing_recipient: datetime | None
    last_incoming_sender: datetime | None
    last_incoming_recipient: datetime | None
    last_outgoing_recipient: datetime | None


class InteractionStore:
    def __init__(self, db: Path):
        self.con = open_readonly(db)
        self.tables = coredata.tables(self.con)

    def close(self) -> None:
        self.con.close()

    def __enter__(self) -> InteractionStore:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def recipients(self) -> dict[int, list[int]]:
        """interaction pk -> recipient contact pks."""
        lt = coredata.link_table(self.con, "INTERACTIONRECIPIENT")
        if not lt:
            return {}
        name, cols = lt
        inter = coredata.col_ending(cols, "INTERACTIONRECIPIENT")
        rec = next((c for c in cols if c != inter), None)
        out: dict[int, list[int]] = {}
        for i, c in self.con.execute(f'SELECT "{inter}", "{rec}" FROM "{name}"'):
            out.setdefault(i, []).append(c)
        return out

    def keywords(self) -> dict[int, list[str]]:
        if "ZKEYWORDS" not in self.tables:
            return {}
        words = {pk: w for pk, w in self.con.execute("SELECT Z_PK, ZKEYWORD FROM ZKEYWORDS")}
        lt = coredata.link_table(self.con, "KEYWORDS")
        out: dict[int, list[str]] = {}
        if not lt:
            return out
        name, cols = lt
        inter = next((c for c in cols if "INTERACTIONS" in c), None)
        kw = next((c for c in cols if c.endswith("KEYWORDS")), None)
        if inter and kw:
            for i, k in self.con.execute(f'SELECT "{inter}", "{kw}" FROM "{name}"'):
                if k in words:
                    out.setdefault(i, []).append(words[k])
        return out

    def contacts(self) -> Iterator[Contact]:
        if "ZCONTACTS" not in self.tables:
            return
        wanted = ["Z_PK", "ZIDENTIFIER", "ZCUSTOMIDENTIFIER", "ZDISPLAYNAME", "ZPERSONID", "ZPERSONIDTYPE", "ZTYPE",
                  "ZDISPLAYTYPE", "ZINCOMINGSENDERCOUNT", "ZINCOMINGRECIPIENTCOUNT", "ZOUTGOINGRECIPIENTCOUNT",
                  "ZCREATIONDATE", "ZFIRSTINCOMINGSENDERDATE", "ZFIRSTINCOMINGRECIPIENTDATE",
                  "ZFIRSTOUTGOINGRECIPIENTDATE", "ZLASTINCOMINGSENDERDATE", "ZLASTINCOMINGRECIPIENTDATE",
                  "ZLASTOUTGOINGRECIPIENTDATE"]
        for r in coredata.select_existing(self.con, "ZCONTACTS", wanted):
            yield Contact(
                r["Z_PK"], r["ZIDENTIFIER"], r["ZCUSTOMIDENTIFIER"], r["ZDISPLAYNAME"], r["ZPERSONID"],
                r["ZPERSONIDTYPE"], r["ZTYPE"], r["ZDISPLAYTYPE"], r["ZINCOMINGSENDERCOUNT"],
                r["ZINCOMINGRECIPIENTCOUNT"], r["ZOUTGOINGRECIPIENTCOUNT"], date(r["ZCREATIONDATE"]),
                date(r["ZFIRSTINCOMINGSENDERDATE"]), date(r["ZFIRSTINCOMINGRECIPIENTDATE"]),
                date(r["ZFIRSTOUTGOINGRECIPIENTDATE"]), date(r["ZLASTINCOMINGSENDERDATE"]),
                date(r["ZLASTINCOMINGRECIPIENTDATE"]), date(r["ZLASTOUTGOINGRECIPIENTDATE"]),
            )

    def interactions(self) -> Iterator[Interaction]:
        if "ZINTERACTIONS" not in self.tables:
            return
        recips = self.recipients()
        kws = self.keywords()
        wanted = ["Z_PK", "ZUUID", "ZBUNDLEID", "ZTARGETBUNDLEID", "ZDIRECTION", "ZMECHANISM", "ZISRESPONSE",
                  "ZSTARTDATE", "ZENDDATE", "ZCREATIONDATE", "ZUPDATEDATE", "ZACCOUNT", "ZDOMAINIDENTIFIER",
                  "ZDERIVEDINTENTIDENTIFIER", "ZGROUPNAME", "ZCONTENTURL", "ZLOCATIONUUID", "ZSENDER",
                  "ZRECIPIENTCOUNT"]
        for r in coredata.select_existing(self.con, "ZINTERACTIONS", wanted):
            pk = r["Z_PK"]
            yield Interaction(
                pk, r["ZUUID"], r["ZBUNDLEID"], r["ZTARGETBUNDLEID"], r["ZDIRECTION"], r["ZMECHANISM"],
                None if r["ZISRESPONSE"] is None else bool(r["ZISRESPONSE"]),
                date(r["ZSTARTDATE"]), date(r["ZENDDATE"]), date(r["ZCREATIONDATE"]), date(r["ZUPDATEDATE"]),
                r["ZACCOUNT"], r["ZDOMAINIDENTIFIER"], r["ZDERIVEDINTENTIDENTIFIER"], r["ZGROUPNAME"],
                r["ZCONTENTURL"], r["ZLOCATIONUUID"], r["ZSENDER"], r["ZRECIPIENTCOUNT"],
                recips.get(pk, []), kws.get(pk, []),
            )
