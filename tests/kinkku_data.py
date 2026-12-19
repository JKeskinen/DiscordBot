"""KINKKUKISA 2026 -fixturet (Metrix API JSON + seuran aktiivisuussyöte)."""
import json

PARENT, R1, R2 = "3842644", "3851330", "3851461"
PARS = [3, 3, 4, 3, 3, 4, 3, 3, 4, 3, 3, 4, 3, 3, 4, 4]   # 16 väylää, par 54
assert sum(PARS) == 54 and len(PARS) == 16
AVOIN, AMA = "Avoin", "Amatöörit Metrixrating =<900"
PLAYERS = [  # name, id, class, r1, r2
    ("Jukka Nimell", 54691, AVOIN, 47, 49), ("Julius Ollikkala", 125529, AVOIN, 52, 46),
    ("Niko Kinnunen", 81103, AVOIN, 52, 47), ("Petja Koivisto", 38867, AVOIN, 50, 50),
    ("Harri Paavola", 50341, AVOIN, 53, 48), ("Marko Jokimäki", 9634, AVOIN, 50, 55),
    ("Tommy Backman", 38780, AVOIN, 53, 54), ("Touko Sinisalmi", 130711, AVOIN, 55, 53),
    ("Jiri Harjula", 223188, AVOIN, 57, 53), ("Sami Yli-villamo", 36615, AVOIN, 55, 55),
    ("Jesse Kuusisto", 212449, AVOIN, 58, 53), ("Elmeri Lähdes", 60775, AVOIN, 56, 57),
    ("Janne Hakanen", 41224, AVOIN, 58, 56), ("Timo Seppälä", 29333, AVOIN, 57, 58),
    ("Jani Ollikkala", 195910, AVOIN, 59, 59), ("Petri Hietaharju", 27663, AVOIN, 58, 62),
    ("Harri Salonen", 178033, AMA, 53, 58), ("Jari Hangas", 99737, AMA, 58, 56),
    ("Jan-Erik Niemi", 225441, AMA, 61, 54), ("Jukka Harjula", 48096, AMA, 57, 59),
    ("Markku(Paappa) Vuoto", 38453, AMA, 59, 59), ("Vesa Hakala", 40975, AMA, 64, 60),
    ("Jarmo Penttilä", 85319, AMA, 63, 62),
]
MEMBERS = {"50341": "Harri Paavola", "130711": "Touko Sinisalmi", "48096": "Jukka Harjula"}


def holes(total):
    scores = list(PARS)
    diff = total - 54
    i = 0
    while diff:
        step = 1 if diff > 0 else -1
        if step < 0 and scores[i % 16] <= 2:
            i += 1
            continue
        scores[i % 16] += step
        diff -= step
        i += 1
    assert sum(scores) == total
    return [{"Result": str(s), "Diff": s - p, "OB": 0} for s, p in zip(scores, PARS)]


def places(idx):
    out = {}
    for cls in (AVOIN, AMA):
        ps = [p for p in PLAYERS if p[2] == cls]
        for p in ps:
            out[p[1]] = 1 + sum(1 for o in ps if o[idx] < p[idx])
    return out


def round_json(cid, name, idx, time):
    pl = places(idx)
    results = [{
        "UserID": str(p[1]), "Name": p[0], "ClassName": p[2], "Sum": p[idx], "Diff": p[idx] - 54,
        "Place": pl[p[1]], "DNF": None, "PlayerResults": holes(p[idx]),
    } for p in sorted(PLAYERS, key=lambda p: (p[2] != AVOIN, pl[p[1]]))]
    return json.dumps({"Competition": {
        "ID": int(cid), "Name": name, "Type": "1", "Date": "2026-12-19", "Time": time,
        "CourseName": "Kinkkurata &rarr; Main", "CourseID": "99999",
        "Tracks": [{"Number": str(i + 1), "Par": str(p)} for i, p in enumerate(PARS)],
        "Results": results, "SubCompetitions": [], "WeeklyHC": [],
    }})


ROUND1 = round_json(R1, "KINKKUKISA 2026 &rarr; Kierros 1", 3, "09:52:00")
ROUND2 = round_json(R2, "KINKKUKISA 2026 &rarr; 2. Kierros", 4, "12:40:00")
PARENT_JSON = json.dumps({"Competition": {
    "ID": int(PARENT), "Name": "KINKKUKISA 2026", "Type": "1", "Date": "2026-12-19", "Time": "09:52:00",
    "CourseName": "Kinkkurata &rarr; Main", "CourseID": "99999",
    "Tracks": [{"Number": str(i + 1), "Par": str(p)} for i, p in enumerate(PARS)],
    "Results": [], "WeeklyHC": [],
    "SubCompetitions": [{"ID": int(R1), "Name": "Kierros 1"}, {"ID": int(R2), "Name": "2. Kierros"}],
}})
API = {PARENT: PARENT_JSON, R1: ROUND1, R2: ROUND2}


class FakeHttp:
    def __init__(self):
        self.calls = []

    async def get_text(self, url):
        cid = url.rsplit("id=", 1)[-1]
        self.calls.append(cid)
        return API[cid]


def feed_row(pid, name, event, comp, text, when):
    return (f'<tr data-name="{name}" data-eventname="{event}"><td>'
            f'<a href="https://discgolfmetrix.com/player/{pid}">{name}</a> {text}</td>'
            f'<td><a href="https://discgolfmetrix.com/{comp}">{event}</a>'
            f'<span class="competition-date">{when}</span></td></tr>')


def _feed():
    rows = []
    for p in PLAYERS:
        if str(p[1]) not in MEMBERS:
            continue
        for idx, cid, ev, when in ((3, R1, "KINKKUKISA 2026 &rarr; Kierros 1", "19.12.2026 09:52"),
                                   (4, R2, "KINKKUKISA 2026 &rarr; 2. Kierros", "19.12.2026 12:40")):
            d = p[idx] - 54
            par = "E" if d == 0 else f"{d:+d}"
            rows.append(feed_row(p[1], p[0], ev, cid, f"pelasi kierroksen: {par} | Kinkkurata", when))
    # Pyhäniemen viikkokisat su 13.12. (toinen kisa samalla viikolla? ei: 13.12. on edellinen viikko)
    t = "".join(rows)
    return f'<div class="show-for-small-only"><table>{t}</table></div><div class="show-for-medium"><table>{t}</table></div>'


FEED = _feed()

EXPECTED = {  # Metrix lopputulos
    AVOIN: [("Jukka Nimell", 1, 96, "-12"), ("Julius Ollikkala", 2, 98, "-10"), ("Niko Kinnunen", 3, 99, "-9"),
            ("Petja Koivisto", 4, 100, "-8"), ("Harri Paavola", 5, 101, "-7"), ("Marko Jokimäki", 6, 105, "-3"),
            ("Tommy Backman", 7, 107, "-1"), ("Touko Sinisalmi", 8, 108, "E"), ("Jiri Harjula", 9, 110, "+2"),
            ("Sami Yli-villamo", 9, 110, "+2"), ("Jesse Kuusisto", 11, 111, "+3"), ("Elmeri Lähdes", 12, 113, "+5"),
            ("Janne Hakanen", 13, 114, "+6"), ("Timo Seppälä", 14, 115, "+7"), ("Jani Ollikkala", 15, 118, "+10"),
            ("Petri Hietaharju", 16, 120, "+12")],
    AMA: [("Harri Salonen", 1, 111, "+3"), ("Jari Hangas", 2, 114, "+6"), ("Jan-Erik Niemi", 3, 115, "+7"),
          ("Jukka Harjula", 4, 116, "+8"), ("Markku(Paappa) Vuoto", 5, 118, "+10"), ("Vesa Hakala", 6, 124, "+16"),
          ("Jarmo Penttilä", 7, 125, "+17")],
}
