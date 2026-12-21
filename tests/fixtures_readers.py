"""Synthetic stores for the typed readers. Every value here is made up."""

from __future__ import annotations

import plistlib
import sqlite3
from pathlib import Path

from applekg import codec
from tests.conftest import pb_bytes, write_segb2


def write_portrait_stream(path: Path, payload: bytes) -> None:
    """PersonalizationPortrait layout: streams/<Stream>/local/<segment> (no visibility level)."""
    write_segb2(path, [(1, 7.0e8, payload)])


def write_set_db(path: Path, compressed: bool) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.executescript("""
        CREATE TABLE content (content_hash INTEGER PRIMARY KEY, content BLOB);
        CREATE TABLE metacontent (instance_hash INTEGER PRIMARY KEY, metacontent BLOB);
        CREATE TABLE metacontent_field (instance_hash INTEGER PRIMARY KEY, FB9FC TEXT, FB9FE TEXT);
        CREATE TABLE metacontent_provenance (device_row_id INTEGER, source_item_id_hash INTEGER, instance_hash INTEGER,
            content_hash INTEGER, sequence_number INTEGER, deleted_run_length INTEGER, written_date INTEGER,
            deleted_date INTEGER);
        CREATE TABLE keyvalue (key TEXT, string_value TEXT, integer_value INTEGER, data_value BLOB);
    """)
    for i, name in enumerate(["Sam Sample note", "Groceries"], start=1):
        body = pb_bytes(1, b"NoteEntity") + pb_bytes(6, pb_bytes(3, name.encode()))
        blob = b"\x01" + codec.lzfse_compress(body) if compressed else body
        con.execute("INSERT INTO content VALUES (?, ?)", (100 + i, blob))
        con.execute("INSERT INTO metacontent VALUES (?, ?)", (200 + i, pb_bytes(1, f"ID-{i}".encode())))
        con.execute("INSERT INTO metacontent_field VALUES (?, ?, ?)", (200 + i, "NoteEntity", f"ID-{i}"))
        con.execute("INSERT INTO metacontent_provenance VALUES (1, ?, ?, ?, ?, 0, ?, NULL)",
                    (300 + i, 200 + i, 100 + i, i, 1_790_000_000_000_000 + i))
    con.execute("INSERT INTO metacontent_provenance VALUES (1, 399, 299, 199, 3, 0, 1790000000000000, 1790000100000000)")
    con.execute("INSERT INTO keyvalue VALUES ('lastDeltaDate', NULL, 1790000000000000, NULL)")
    con.commit()
    con.close()


def write_interactions(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.executescript("""
        CREATE TABLE Z_PRIMARYKEY (Z_ENT INTEGER, Z_NAME TEXT, Z_SUPER INTEGER, Z_MAX INTEGER);
        CREATE TABLE ZCONTACTS (Z_PK INTEGER PRIMARY KEY, Z_ENT INTEGER, Z_OPT INTEGER, ZIDENTIFIER TEXT,
            ZDISPLAYNAME TEXT, ZPERSONID TEXT, ZINCOMINGSENDERCOUNT INTEGER, ZOUTGOINGRECIPIENTCOUNT INTEGER,
            ZLASTOUTGOINGRECIPIENTDATE TIMESTAMP);
        CREATE TABLE ZINTERACTIONS (Z_PK INTEGER PRIMARY KEY, Z_ENT INTEGER, Z_OPT INTEGER, ZUUID TEXT, ZBUNDLEID TEXT,
            ZDIRECTION INTEGER, ZMECHANISM INTEGER, ZSTARTDATE TIMESTAMP, ZENDDATE TIMESTAMP, ZSENDER INTEGER,
            ZRECIPIENTCOUNT INTEGER, ZACCOUNT TEXT);
        CREATE TABLE Z_2INTERACTIONRECIPIENT (Z_2RECIPIENTS INTEGER, Z_3INTERACTIONRECIPIENT INTEGER);
        CREATE TABLE ZKEYWORDS (Z_PK INTEGER PRIMARY KEY, ZKEYWORD TEXT);
        CREATE TABLE Z_3KEYWORDS (Z_3INTERACTIONS1 INTEGER, Z_4KEYWORDS INTEGER);
    """)
    con.executemany("INSERT INTO ZCONTACTS VALUES (?,2,1,?,?,?,?,?,?)", [
        (1, "sam@example.com", "Sam Sample", "CN-1", 3, 5, 7.0e8),
        (2, "+15550100", "Alex Example", None, 0, 1, 6.9e8),
    ])
    con.executemany("INSERT INTO ZINTERACTIONS VALUES (?,3,1,?,?,?,?,?,?,?,?,?)", [
        (10, "U-10", "com.apple.MobileSMS", 1, 4, 7.0e8, 7.0e8 + 5, None, 2, "acct"),
        (11, "U-11", "com.apple.mail", 0, 0, 7.1e8, None, 1, 1, None),
    ])
    con.executemany("INSERT INTO Z_2INTERACTIONRECIPIENT VALUES (?, ?)", [(1, 10), (2, 10), (2, 11)])
    con.execute("INSERT INTO ZKEYWORDS VALUES (1, 'lunch')")
    con.execute("INSERT INTO Z_3KEYWORDS VALUES (10, 1)")
    con.commit()
    con.close()


def write_knowledge(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.executescript("""
        CREATE TABLE ZOBJECT (Z_PK INTEGER PRIMARY KEY, Z_ENT INTEGER, ZSTREAMNAME TEXT, ZSTARTDATE TIMESTAMP,
            ZENDDATE TIMESTAMP, ZVALUESTRING TEXT, ZVALUEINTEGER INTEGER, ZSOURCE INTEGER,
            ZSTRUCTUREDMETADATA INTEGER, ZSECONDSFROMGMT INTEGER);
        CREATE TABLE ZSOURCE (Z_PK INTEGER PRIMARY KEY, Z_ENT INTEGER, Z_OPT INTEGER, ZBUNDLEID TEXT, ZITEMID TEXT);
        CREATE TABLE ZSTRUCTUREDMETADATA (Z_PK INTEGER PRIMARY KEY, Z_ENT INTEGER, Z_OPT INTEGER,
            Z_DKAPPLICATIONACTIVITYMETADATAKEY__ACTIVITYTYPE TEXT, Z_DKNOWPLAYINGMETADATAKEY__ARTIST TEXT);
        CREATE TABLE ZCUSTOMMETADATA (Z_PK INTEGER PRIMARY KEY, ZNAME TEXT, ZSTRINGVALUE TEXT, ZINTEGERVALUE INTEGER,
            ZDOUBLEVALUE REAL, ZDATEVALUE TIMESTAMP, ZBINARYVALUE BLOB);
        CREATE TABLE Z_4EVENT (Z_4CUSTOMMETADATA INTEGER, Z_11EVENT INTEGER);
    """)
    con.execute("INSERT INTO ZSOURCE VALUES (1, 1, 1, 'com.apple.Safari', 'item-1')")
    con.execute("INSERT INTO ZSTRUCTUREDMETADATA VALUES (1, 1, 1, 'com.apple.Safari.browse', NULL)")
    con.executemany("INSERT INTO ZOBJECT VALUES (?,?,?,?,?,?,?,?,?,?)", [
        (1, 11, "/app/usage", 7.0e8, 7.0e8 + 30, "com.apple.Safari", None, 1, 1, -18000),
        (2, 11, "/display/isBacklit", 7.0e8, 7.0e8 + 10, None, 1, None, None, -18000),
        (3, 5, None, None, None, None, None, None, None, None),  # not an event
    ])
    con.execute("INSERT INTO ZCUSTOMMETADATA VALUES (1, 'reason', 'user', NULL, NULL, NULL, NULL)")
    con.execute("INSERT INTO Z_4EVENT VALUES (1, 1)")
    con.commit()
    con.close()


def write_photos(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.executescript("""
        CREATE TABLE ZPERSON (Z_PK INTEGER PRIMARY KEY, ZPERSONUUID TEXT, ZDISPLAYNAME TEXT, ZFULLNAME TEXT,
            ZFACECOUNT INTEGER, ZTYPE INTEGER, ZVERIFIEDTYPE INTEGER, ZMERGETARGETPERSON INTEGER, ZMDID TEXT,
            ZCONTACTMATCHINGDICTIONARY BLOB);
        CREATE TABLE ZDETECTEDFACE (Z_PK INTEGER PRIMARY KEY, ZUUID TEXT, ZPERSONFORFACE INTEGER, ZASSETFORFACE INTEGER,
            ZQUALITY REAL, ZMANUAL INTEGER, ZHIDDEN INTEGER);
        CREATE TABLE ZASSET (Z_PK INTEGER PRIMARY KEY, ZUUID TEXT, ZDATECREATED TIMESTAMP, ZLATITUDE REAL,
            ZLONGITUDE REAL, ZKIND INTEGER, ZFAVORITE INTEGER, ZHIDDEN INTEGER, ZTRASHEDSTATE INTEGER, ZMOMENT INTEGER,
            ZFILENAME TEXT);
        CREATE TABLE ZMOMENT (Z_PK INTEGER PRIMARY KEY, ZUUID TEXT, ZSTARTDATE TIMESTAMP, ZENDDATE TIMESTAMP,
            ZTITLE TEXT, ZCACHEDCOUNT INTEGER);
    """)
    cm = plistlib.dumps({"contactIdentifier": "CN-1"}, fmt=plistlib.FMT_BINARY)
    con.executemany("INSERT INTO ZPERSON VALUES (?,?,?,?,?,?,?,?,?,?)", [
        (1, "P-1", "Sam", "Sam Sample", 12, 0, 1, None, "123", cm),
        (2, "P-2", None, None, 3, 0, 0, None, None, None),
    ])
    con.execute("INSERT INTO ZASSET VALUES (1, 'A-1', 7.0e8, 51.5, -0.12, 0, 1, 0, 0, 1, 'IMG_1.HEIC')")
    con.execute("INSERT INTO ZASSET VALUES (2, 'A-2', 7.0e8, -180.0, -180.0, 1, 0, 0, 0, 1, 'IMG_2.MOV')")
    con.executemany("INSERT INTO ZDETECTEDFACE VALUES (?,?,?,?,?,?,?)",
                    [(1, "F-1", 1, 1, 0.9, 0, 0), (2, "F-2", 2, 1, 0.5, 0, 0)])
    con.execute("INSERT INTO ZMOMENT VALUES (1, 'M-1', 7.0e8, 7.0e8 + 3600, 'London', 2)")
    con.commit()
    con.close()


def write_artifact(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE interactions (rowid INTEGER PRIMARY KEY, id TEXT, bundleId TEXT, startDate REAL, "
                "fields BLOB, mixed)")
    con.executemany("INSERT INTO interactions VALUES (?,?,?,?,?,?)", [
        (1, "i-1", "com.apple.MobileSMS", 7.0e8, pb_bytes(1, b"x"), 5),
        (2, "i-2", "com.apple.mail", 7.1e8, None, "five"),
    ])
    con.execute("CREATE VIRTUAL TABLE entitiesFTS USING fts5(fieldsTokens)")
    con.commit()
    con.close()


def write_addressbook(path: Path) -> None:
    """A tiny AddressBook-v22.abcddb: two contacts, a group, the me card."""
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.executescript("""
        CREATE TABLE Z_PRIMARYKEY (Z_ENT INTEGER, Z_NAME VARCHAR, Z_SUPER INTEGER, Z_MAX INTEGER);
        INSERT INTO Z_PRIMARYKEY VALUES (19, 'ABCDGroup', 0, 1), (22, 'ABCDContact', 0, 3);
        CREATE TABLE ZABCDRECORD (Z_PK INTEGER PRIMARY KEY, Z_ENT INTEGER, ZUNIQUEID VARCHAR, ZFIRSTNAME VARCHAR,
            ZMIDDLENAME VARCHAR, ZLASTNAME VARCHAR, ZNICKNAME VARCHAR, ZORGANIZATION VARCHAR, ZDEPARTMENT VARCHAR,
            ZJOBTITLE VARCHAR, ZBIRTHDAY TIMESTAMP, ZCREATIONDATE TIMESTAMP, ZMODIFICATIONDATE TIMESTAMP,
            ZDISPLAYFLAGS INTEGER, ZCONTAINERWHERECONTACTISME INTEGER, ZNAME VARCHAR);
        INSERT INTO ZABCDRECORD VALUES
          (1, 22, 'C-1:ABPerson', 'Sam', NULL, 'Sample', NULL, 'Example Corp', NULL, 'Engineer', 3.0e8, 6.0e8, 7.0e8, 0, 5, NULL),
          (2, 22, 'C-2:ABPerson', NULL, NULL, NULL, NULL, 'Fictional Bakery', NULL, NULL, NULL, 6.0e8, 6.0e8, 1, NULL, NULL),
          (3, 19, 'G-1:ABGroup', NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, 0, NULL, 'Friends');
        CREATE TABLE ZABCDEMAILADDRESS (Z_PK INTEGER PRIMARY KEY, ZOWNER INTEGER, ZORDERINGINDEX INTEGER,
            ZADDRESS VARCHAR, ZLABEL VARCHAR);
        INSERT INTO ZABCDEMAILADDRESS VALUES (1, 1, 0, 'sam@example.com', '_$!<Home>!$_');
        CREATE TABLE ZABCDPHONENUMBER (Z_PK INTEGER PRIMARY KEY, ZOWNER INTEGER, ZORDERINGINDEX INTEGER,
            ZFULLNUMBER VARCHAR, ZLABEL VARCHAR);
        INSERT INTO ZABCDPHONENUMBER VALUES (1, 1, 1, '+1 555 0102', '_$!<Work>!$_'), (2, 1, 0, '+1 555 0101', '_$!<Mobile>!$_');
        CREATE TABLE ZABCDPOSTALADDRESS (Z_PK INTEGER PRIMARY KEY, ZOWNER INTEGER, ZORDERINGINDEX INTEGER,
            ZSTREET VARCHAR, ZCITY VARCHAR, ZLABEL VARCHAR);
        INSERT INTO ZABCDPOSTALADDRESS VALUES (1, 2, 0, '1 Main St', 'Test Town', '_$!<Work>!$_');
        CREATE TABLE ZABCDRELATEDNAME (Z_PK INTEGER PRIMARY KEY, ZOWNER INTEGER, ZORDERINGINDEX INTEGER,
            ZNAME VARCHAR, ZLABEL VARCHAR);
        INSERT INTO ZABCDRELATEDNAME VALUES (1, 1, 0, 'Pat Sample', '_$!<Sister>!$_');
        CREATE TABLE Z_22PARENTGROUPS (Z_22CONTACTS INTEGER, Z_19PARENTGROUPS1 INTEGER);
        INSERT INTO Z_22PARENTGROUPS VALUES (1, 3);
        CREATE TABLE Z_18PARENTGROUPS (Z_18CHILDGROUPS INTEGER, Z_19PARENTGROUPS INTEGER);
    """)
    con.commit()
    con.close()


def write_calendar(path: Path) -> None:
    """A tiny Calendar.sqlitedb: a one-off event with attendees, a weekly one, a reminder."""
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.executescript("""
        CREATE TABLE Store (ROWID INTEGER PRIMARY KEY, name TEXT);
        INSERT INTO Store VALUES (1, 'iCloud');
        CREATE TABLE Calendar (ROWID INTEGER PRIMARY KEY, store_id INTEGER, title TEXT, color TEXT, type TEXT);
        INSERT INTO Calendar VALUES (1, 1, 'Home', '#FF0000', 'caldav');
        CREATE TABLE Location (ROWID INTEGER PRIMARY KEY, title TEXT, address TEXT, latitude REAL, longitude REAL);
        INSERT INTO Location VALUES (1, 'Fictional Park', '2 Park Rd', 47.6, -122.3);
        CREATE TABLE Identity (display_name TEXT, address TEXT, first_name TEXT, last_name TEXT);
        INSERT INTO Identity VALUES ('Sam Sample', 'mailto:sam@example.com', 'Sam', 'Sample'),
                                    ('Me', 'mailto:me@example.com', NULL, NULL);
        CREATE TABLE Participant (ROWID INTEGER PRIMARY KEY, entity_type INTEGER, type INTEGER, status INTEGER,
            role INTEGER, identity_id INTEGER, owner_id INTEGER, email TEXT, phone_number TEXT, is_self INTEGER);
        INSERT INTO Participant VALUES (1, 7, 1, 2, 1, 1, 1, NULL, NULL, 0), (2, 7, 1, 2, 1, 2, 1, 'me@example.com', NULL, 1),
                                       (3, 8, 1, 0, 0, 1, 1, 'sam@example.com', NULL, 0);
        CREATE TABLE CalendarItem (ROWID INTEGER PRIMARY KEY, summary TEXT, description TEXT, start_date REAL,
            start_tz TEXT, end_date REAL, all_day INTEGER, calendar_id INTEGER, location_id INTEGER,
            organizer_id INTEGER, status INTEGER, availability INTEGER, has_recurrences INTEGER, url TEXT,
            conference_url TEXT, creation_date REAL, last_modified REAL, due_date REAL, completion_date REAL,
            entity_type INTEGER, UUID TEXT);
        INSERT INTO CalendarItem VALUES
          (1, 'Picnic', 'bring food', 7.0e8, 'UTC', 7.0e8 + 7200, 0, 1, 1, 3, 1, 0, 0, NULL, NULL, 6.9e8, 6.9e8, NULL, NULL, 2, 'E-1'),
          (2, 'Standup', NULL, 6.99e8, 'UTC', 6.99e8 + 900, 0, 1, NULL, NULL, 1, 0, 1, NULL, 'https://meet.example.com/x', 6.9e8, 6.9e8, NULL, NULL, 2, 'E-2'),
          (3, 'Buy milk', NULL, NULL, NULL, NULL, 0, 1, NULL, NULL, 0, 0, 0, NULL, NULL, 6.9e8, 6.9e8, 7.0e8, 7.0e8 + 60, 3, 'R-1');
        CREATE TABLE OccurrenceCache (day REAL, event_id INTEGER, calendar_id INTEGER, store_id INTEGER,
            occurrence_date REAL, occurrence_start_date REAL, occurrence_end_date REAL);
        INSERT INTO OccurrenceCache VALUES (6.99e8, 2, 1, 1, 6.99e8, 6.99e8, 6.99e8 + 900),
                                           (6.99e8 + 604800, 2, 1, 1, 6.99e8 + 604800, 6.99e8 + 604800, 6.99e8 + 605700),
                                           (7.0e8, 1, 1, 1, 7.0e8, 7.0e8, 7.0e8 + 7200);
    """)
    con.commit()
    con.close()
