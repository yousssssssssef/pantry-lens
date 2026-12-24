"""Countries, and a fast answer to "which catalog products are sold there?".

The catalog stores countries as text, so filtering 4.45 million rows by country would scan
them all. A small side file holds one (country, product) pair per row instead. It is derived
from the catalog, rebuilt when the catalog changes, and safe to delete.
"""

import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

# ISO 3166 code: the name that Open Food Facts uses, then other spellings found in its data.
COUNTRIES = {
    line.split(" ", 1)[0]: line.split(" ", 1)[1].split("|")
    for line in """\
AD andorra
AE united arab emirates|emirats arabes unis|dubaï
AF afghanistan
AG antigua and barbuda
AI anguilla
AL albania
AM armenia
AO angola
AR argentina
AS american samoa
AT austria
AU australia
AW aruba
AX aland islands
AZ azerbaijan
BA bosnia and herzegovina
BB barbados
BD bangladesh
BE belgium|belgique|nl:belgie
BF burkina faso
BG bulgaria
BH bahrain
BI burundi
BJ benin
BM bermuda
BN brunei
BO bolivia
BQ caribbean netherlands|bonaire|sint eustatius
BR brazil
BS the bahamas
BT bhutan
BW botswana
BY belarus
BZ belize
CA canada
CD democratic republic of the congo
CF central african republic
CG republic of the congo
CH switzerland|suisse|schweiz
CI cote d ivoire
CK cook islands
CL chile
CM cameroon
CN china
CO colombia
CR costa rica
CU cuba
CV cape verde
CW curacao
CY cyprus
CZ czech republic|česko
DE germany|deutschland|allemagne
DJ djibouti
DK denmark
DM dominica
DO dominican republic
DZ algeria
EC ecuador
EE estonia
EG egypt
ER eritrea
ES spain
ET ethiopia
FI finland
FJ fiji
FK falkland islands
FM micronesia
FO faroe islands
FR france|francia|frankreich|fr:francia
GA gabon
GB united kingdom|scotland|angleterre
GD grenada
GE georgia
GF french guiana
GG guernsey
GH ghana
GI gibraltar
GL greenland
GM gambia
GN guinea
GP guadeloupe
GQ equatorial guinea
GR greece|ελλάδα
GT guatemala
GU guam
GW guinea bissau
GY guyana
HK hong kong
HN honduras
HR croatia
HT haiti
HU hungary
ID indonesia
IE ireland
IL israel|ישראל
IM isle of man
IN india
IQ iraq
IR iran
IS iceland
IT italy
JE jersey
JM jamaica
JO jordan
JP japan|日本
KE kenya
KG kyrgyzstan
KH cambodia
KI kiribati
KM comoros
KN saint kitts and nevis
KP north korea
KR south korea
KW kuwait
KY cayman islands
KZ kazakhstan
LA laos
LB lebanon
LC saint lucia
LI liechtenstein
LK sri lanka
LR liberia
LS lesotho
LT lithuania
LU luxembourg
LV latvia
LY libya
MA morocco|maroc|المغرب
MC monaco
MD moldova
ME montenegro
MF saint martin
MG madagascar
MH marshall islands
MK north macedonia|republic of macedonia
ML mali
MM myanmar
MN mongolia
MO macau
MP northern mariana islands
MQ martinique
MR mauritania
MS montserrat
MT malta
MU mauritius
MV maldives
MW malawi
MX mexico
MY malaysia
MZ mozambique
NA namibia
NC new caledonia
NE niger
NG nigeria
NI nicaragua
NL netherlands|nederland|нидерланды
NO norway
NP nepal
NR nauru
NU niue
NZ new zealand
OM oman
PA panama
PE peru
PF french polynesia
PG papua new guinea
PH philippines
PK pakistan
PL poland
PM saint pierre and miquelon
PR puerto rico
PS palestinian territories|state of palestine
PT portugal
PW palau
PY paraguay
QA qatar
RE reunion|la réunion
RO romania
RS serbia
RU russia
RW rwanda
SA saudi arabia
SB solomon islands
SC seychelles
SD sudan
SE sweden|sverige
SG singapore
SI slovenia
SK slovakia
SL sierra leone
SM san marino
SN senegal
SO somalia
SR suriname
SS south sudan
ST sao tome and principe
SV el salvador
SX sint maarten
SY syria
SZ eswatini|swaziland
TC turks and caicos islands
TD chad
TG togo
TH thailand|th:ไทย
TJ tajikistan
TL timor leste
TM turkmenistan
TN tunisia|tunisia,
TO tonga
TR turkey|türkiye|turkiye
TT trinidad and tobago
TV tuvalu
TW taiwan|zh:台灣
TZ tanzania
UA ukraine
UG uganda
US united states
UY uruguay
UZ uzbekistan
VC saint vincent and the grenadines
VE venezuela
VG british virgin islands
VI virgin islands of the united states
VN vietnam
VU vanuatu
WF wallis and futuna
WS samoa
XK kosovo
YE yemen
YT mayotte
ZA south africa
ZM zambia
ZW zimbabwe""".splitlines()
}
CODE = {name: code for code, names in COUNTRIES.items() for name in names}


def name(code):
    """A readable name, for example "Bosnia and Herzegovina"."""
    small = ("and", "of", "the", "d")
    words = COUNTRIES[code][0].split()
    return " ".join(w if n and w in small else w.capitalize() for n, w in enumerate(words))


def codes(text):
    """ISO codes for the comma separated country text of one catalog row."""
    return {CODE[t] for t in text.lower().split(", ") if t in CODE}


def side_file(catalog):
    return Path(catalog).with_name(Path(catalog).stem + "-countries.sqlite3")


def ready(catalog, built):
    """Counts per country, or None when the side file is missing or older than the catalog."""
    path = side_file(catalog)
    if not path.exists():
        return None
    with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as db:
        note = dict(db.execute("SELECT key,value FROM note"))
    return json.loads(note["counts"]) if note.get("built") == str(built) else None


def build(catalog, built):
    """Write the side file next to the catalog in one step and return the counts."""
    path = side_file(catalog)
    partial = path.with_suffix(f".{os.getpid()}.part")
    partial.unlink(missing_ok=True)
    known, counts = {}, {}
    try:
        with closing(sqlite3.connect(f"file:{catalog}?mode=ro&immutable=1", uri=True)) as source:
            pairs = []
            for product, text in source.execute("SELECT id,countries FROM products"):
                if text not in known:
                    known[text] = codes(text or "")
                pairs.extend((code, product) for code in known[text])
        pairs.sort()
        for code, _ in pairs:
            counts[code] = counts.get(code, 0) + 1
        with closing(sqlite3.connect(partial)) as db, db:
            db.executescript(
                "PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;"
                "CREATE TABLE sold(country TEXT, id INTEGER, PRIMARY KEY(country,id)) WITHOUT ROWID;"
                "CREATE TABLE note(key TEXT PRIMARY KEY, value TEXT);"
            )
            db.executemany("INSERT INTO sold VALUES(?,?)", pairs)
            db.executemany(
                "INSERT INTO note VALUES(?,?)",
                [("built", str(built)), ("counts", json.dumps(counts))],
            )
        partial.replace(path)
    finally:
        partial.unlink(missing_ok=True)
    return counts
