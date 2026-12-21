"""Photos.sqlite (Core Data): people, faces, assets and moments.

``~/Pictures/<Library>.photoslibrary/database/Photos.sqlite``. Only the parts
that feed a personal knowledge view are read; the file has ~100 tables.

    ZPERSON         a person (named or an unnamed face cluster): display/full
                    name, face count, verified type, contact-matching plist,
                    ZMDID (links to graph.db / IntelligencePlatform)
    ZDETECTEDFACE   one face on one asset -> ZPERSONFORFACE, ZASSETFORFACE
    ZASSET          a photo/video: date, location, kind, favourite/hidden/trashed
    ZMOMENT         a time/place cluster of assets
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from . import codec, coredata
from .coredata import date
from .snapshot import open_readonly


@dataclass
class PhotoPerson:
    pk: int
    uuid: str | None
    display_name: str | None
    full_name: str | None
    face_count: int | None
    type: int | None
    verified_type: int | None
    detection_type: int | None
    age_type: int | None
    gender_type: int | None
    merge_target_pk: int | None
    md_id: str | None
    person_uri: str | None
    is_me_confidence: float | None
    contact_matching: Any  # decoded plist (often holds a contact identifier)


@dataclass
class PhotoFace:
    pk: int
    uuid: str | None
    person_pk: int | None
    asset_pk: int | None
    age_type: int | None
    gender_type: int | None
    quality: float | None
    manual: bool | None
    hidden: bool | None


@dataclass
class PhotoAsset:
    pk: int
    uuid: str | None
    created: datetime | None
    added: datetime | None
    latitude: float | None
    longitude: float | None
    kind: int | None
    favorite: bool | None
    hidden: bool | None
    trashed: bool | None
    moment_pk: int | None
    filename: str | None


@dataclass
class PhotoMoment:
    pk: int
    uuid: str | None
    start: datetime | None
    end: datetime | None
    title: str | None
    subtitle: str | None
    latitude: float | None
    longitude: float | None
    asset_count: int | None


def _bool(v: Any) -> bool | None:
    return None if v is None else bool(v)


def _coord(v: Any) -> float | None:
    # Photos stores -180.0 for "no location".
    return None if v is None or v == -180.0 else float(v)


class PhotosLibrary:
    def __init__(self, db: Path):
        self.con = open_readonly(db)
        self.tables = coredata.tables(self.con)

    def close(self) -> None:
        self.con.close()

    def __enter__(self) -> PhotosLibrary:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def persons(self) -> Iterator[PhotoPerson]:
        if "ZPERSON" not in self.tables:
            return
        wanted = ["Z_PK", "ZPERSONUUID", "ZDISPLAYNAME", "ZFULLNAME", "ZFACECOUNT", "ZTYPE", "ZVERIFIEDTYPE",
                  "ZDETECTIONTYPE", "ZAGETYPE", "ZGENDERTYPE", "ZMERGETARGETPERSON", "ZMDID", "ZPERSONURI",
                  "ZISMECONFIDENCE", "ZCONTACTMATCHINGDICTIONARY"]
        for r in coredata.select_existing(self.con, "ZPERSON", wanted):
            cm = r["ZCONTACTMATCHINGDICTIONARY"]
            cm_val = codec.decode_blob(cm) if cm else None
            if isinstance(cm_val, dict) and cm_val.get("format") == "plist":
                cm_val = cm_val["value"]
            yield PhotoPerson(
                r["Z_PK"], r["ZPERSONUUID"], r["ZDISPLAYNAME"], r["ZFULLNAME"], r["ZFACECOUNT"], r["ZTYPE"],
                r["ZVERIFIEDTYPE"], r["ZDETECTIONTYPE"], r["ZAGETYPE"], r["ZGENDERTYPE"], r["ZMERGETARGETPERSON"],
                None if r["ZMDID"] is None else str(r["ZMDID"]), r["ZPERSONURI"], r["ZISMECONFIDENCE"], cm_val,
            )

    def faces(self) -> Iterator[PhotoFace]:
        if "ZDETECTEDFACE" not in self.tables:
            return
        wanted = ["Z_PK", "ZUUID", "ZPERSONFORFACE", "ZASSETFORFACE", "ZAGETYPE", "ZGENDERTYPE", "ZQUALITY",
                  "ZMANUAL", "ZHIDDEN"]
        for r in coredata.select_existing(self.con, "ZDETECTEDFACE", wanted):
            yield PhotoFace(r["Z_PK"], r["ZUUID"], r["ZPERSONFORFACE"], r["ZASSETFORFACE"], r["ZAGETYPE"],
                            r["ZGENDERTYPE"], r["ZQUALITY"], _bool(r["ZMANUAL"]), _bool(r["ZHIDDEN"]))

    def assets(self) -> Iterator[PhotoAsset]:
        if "ZASSET" not in self.tables:
            return
        wanted = ["Z_PK", "ZUUID", "ZDATECREATED", "ZADDEDDATE", "ZLATITUDE", "ZLONGITUDE", "ZKIND", "ZFAVORITE",
                  "ZHIDDEN", "ZTRASHEDSTATE", "ZMOMENT", "ZFILENAME"]
        for r in coredata.select_existing(self.con, "ZASSET", wanted):
            yield PhotoAsset(r["Z_PK"], r["ZUUID"], date(r["ZDATECREATED"]), date(r["ZADDEDDATE"]),
                             _coord(r["ZLATITUDE"]), _coord(r["ZLONGITUDE"]), r["ZKIND"], _bool(r["ZFAVORITE"]),
                             _bool(r["ZHIDDEN"]), _bool(r["ZTRASHEDSTATE"]), r["ZMOMENT"], r["ZFILENAME"])

    def moments(self) -> Iterator[PhotoMoment]:
        if "ZMOMENT" not in self.tables:
            return
        wanted = ["Z_PK", "ZUUID", "ZSTARTDATE", "ZENDDATE", "ZTITLE", "ZSUBTITLE", "ZAPPROXIMATELATITUDE",
                  "ZAPPROXIMATELONGITUDE", "ZCACHEDCOUNT"]
        for r in coredata.select_existing(self.con, "ZMOMENT", wanted):
            yield PhotoMoment(r["Z_PK"], r["ZUUID"], date(r["ZSTARTDATE"]), date(r["ZENDDATE"]), r["ZTITLE"],
                              r["ZSUBTITLE"], _coord(r["ZAPPROXIMATELATITUDE"]), _coord(r["ZAPPROXIMATELONGITUDE"]),
                              r["ZCACHEDCOUNT"])
