"""Build and search the local, bilingual image-prompt glossary."""

import argparse
import csv
import json
import re
import sqlite3
import unicodedata
from contextlib import closing
from functools import lru_cache
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile


XML_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
CHINESE = re.compile(r"[\u3400-\u9fff]")
CHINESE_RUN = re.compile(r"[0-9\u3400-\u9fff]+")
ENGLISH_RUN = re.compile(r"[a-z0-9]+(?:[ _-][a-z0-9]+)*")
CLAUSE_BREAK = re.compile(r"(?:而是|(?=[而但却](?:不是|并非|非))|[,.!?;。！？；\n]+)")
NEGATED = re.compile(r"不是|并非|而非|不像|不要|别(?:用|写|把|做)|没有|并无")
ANKLE_THIGH = re.compile(
    r"(?:脚踝|足踝|脚腕|踝部)(?:[放搭搁架置压枕倚][在到着于]?)"
    r"(?:对侧|另一侧(?:的)?|另一边(?:的)?|另一条腿(?:的)?|另一腿(?:的)?)?(?:的)?大腿"
)
FIGURE_FOUR = re.compile(r"[4四]字(?:形)?(?:坐姿|坐法|腿姿)|figure[ _-]?four(?:[ _-]sitting)?")
ANKLES_CROSSED = re.compile(r"(?:脚踝|足踝|脚腕|踝部)(?:相互|互相|彼此)?交叉")
GENERIC_ALIASES = {"一个", "一个人", "坐姿", "姿势", "人体", "腿部", "服装", "衣服", "动作", "背景", "风格"}
ENGLISH_STOP = {"a", "an", "and", "at", "for", "in", "of", "on", "she", "the", "to", "with"}
POSE_TAGS = {"crossed_legs", "crossed_ankles", "ankle_crossing_thigh", "figure_four_sitting"}
TAG_WORD = re.compile(r"[a-z0-9]+")
RELATED_WORD_FORMS = {
    "insert": "insertion", "inserted": "insertion", "inserting": "insertion",
    "penetrate": "insertion", "penetrated": "insertion", "penetrating": "insertion",
    "penetration": "insertion", "vaginal": "vagina", "pussy": "vagina",
}
SOURCE_ALIAS_STOP = {
    "性行为", "生殖器", "女性", "男性", "身体部位", "饰品", "道具", "颜色", "服饰", "敞开", "展示", "透视",
}
LOCATION_SUFFIXES = "上中内里外下旁"
COMPOSITION_STOP = ENGLISH_STOP | {"by", "from", "into", "over", "under", "inside", "other"}
QUALIFIED_CHARACTER = re.compile(r"^([^()]+?)_\(([^()]+)\)((?:_\([^()]+\))*)$")
CHARACTER_DESCRIPTION = re.compile(
    r"(?:的(?:一[个名位])?|属于|登场的|出场的|中(?:的)?|系列|官方|可玩)[^。；]{0,13}(?:角色|主角|主人公|NPC)"
    r"|(?:角色|主角|主人公|NPC)[，。,:：；]"
    r"|(?:是|为).{0,24}(?:角色|主角|主人公|NPC)[，。,:：；]",
    re.IGNORECASE,
)
NON_CHARACTER_DESCRIPTION = re.compile(
    r"(?:武器|场景|道具|服装|皮肤|物品|乐曲|游戏道具|地点|变体|替换服装|角色扮演)[，。,:：；]"
)
GENERIC_IDENTITY_NAMES = {"女孩", "男孩", "女人", "男人", "少女", "少年", "旅行者", "人偶", "一条", "东西",
                          "girl", "boy", "woman", "man", "traveler"}
SERIES_TAG_ALIASES = {"kancolle": "kantai_collection"}
FLEET_SERIES = {"azur_lane", "kantai_collection", "warship_girls_r"}
FLEET_PERSONIFICATION = re.compile(r"(?:舰|艦|船|艇|战舰|艦艇).{0,26}(?:拟人化|擬人化|人格化|人形化|舰娘化|艦娘化)")
KNOWN_CHARACTER_SERIES = {
    "ayanami_rei": "neon_genesis_evangelion",
    "ayanami_(warship_girls_r)": "warship_girls_r",
}
AYANAMI_NAMES = {"绫波", "綾波", "ayanami"}
DETACHED_WORK_REFERENCE = re.compile(
    r"海报|招贴|广告|宣传画|印花|服装设计|服装参考|画风|参考图|参考来自|"
    r"\b(?:poster|advertisement|print|style reference|costume reference|fashion reference)\b", re.I,
)
# https://docs.novelai.net/en/image/tags/#other-tags
NOVELAI_TAGS = {"location": ("地点", "NovelAI 专用标签，要求呈现可辨识的地点，室内或室外均可。")}


def normalize(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().replace("_", " ").split())


def workbook_rows(path: Path):
    def joined_text(element):
        return "".join(node.text or "" for node in element.iter(XML_NS + "t"))

    with ZipFile(path) as archive:
        shared = []
        if "xl/sharedStrings.xml" in archive.namelist():
            root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
            shared = [joined_text(item) for item in root]
        with archive.open("xl/worksheets/sheet1.xml") as sheet:
            for _, row in ET.iterparse(sheet, events=("end",)):
                if row.tag != XML_NS + "row":
                    continue
                fields = {}
                for cell in row:
                    column = cell.get("r", "").rstrip("0123456789")
                    if column not in {"A", "B"}:
                        continue
                    value = cell.findtext(XML_NS + "v", "")
                    kind = cell.get("t")
                    if kind == "s" and value:
                        value = shared[int(value)]
                    elif kind == "inlineStr":
                        value = joined_text(cell)
                    fields[column] = value.strip()
                tag = fields.get("A", "").casefold()
                if tag and tag != "english":
                    yield tag, fields.get("B", "")
                row.clear()


def split_aliases(value: str):
    return [part.strip() for part in re.split(r"[,，、;；\n]+", value) if part.strip()]


def alias_rows(records):
    for tag, search, rag in records:
        spellings = {normalize(tag): 2}
        for alias in split_aliases(rag):
            spellings[normalize(alias)] = 1
        for alias in split_aliases(search):
            spellings[normalize(alias)] = 2
        for alias, priority in spellings.items():
            if len(alias) > 1 and alias not in GENERIC_ALIASES:
                yield alias, tag, priority


def build_lexicon(csv_path: Path, xlsx_path: Path, db_path: Path) -> dict:
    if db_path.exists():
        raise FileExistsError(db_path)
    with closing(sqlite3.connect(db_path)) as db, db:
        db.executescript("""
            CREATE TABLE tags (
                tag TEXT PRIMARY KEY,
                search_chinese TEXT NOT NULL DEFAULT '',
                rag_chinese TEXT NOT NULL DEFAULT '',
                definition TEXT NOT NULL DEFAULT '',
                sources INTEGER NOT NULL
            ) WITHOUT ROWID;
            CREATE TABLE aliases (
                term TEXT NOT NULL, tag TEXT NOT NULL, priority INTEGER NOT NULL,
                PRIMARY KEY (term, tag)
            ) WITHOUT ROWID;
            CREATE TABLE metadata (name TEXT PRIMARY KEY, value INTEGER NOT NULL) WITHOUT ROWID;
        """)
        db.executemany("""
            INSERT INTO tags (tag, rag_chinese, sources) VALUES (?, ?, 1)
            ON CONFLICT(tag) DO UPDATE SET rag_chinese = excluded.rag_chinese
        """, workbook_rows(xlsx_path))
        with csv_path.open(encoding="utf-8-sig", newline="") as stream:
            records = (
                (row["name"].strip().casefold(), row["cn_name"].strip(), row["wiki"].strip())
                for row in csv.DictReader(stream) if row["name"].strip()
            )
            db.executemany("""
                INSERT INTO tags (tag, search_chinese, definition, sources) VALUES (?, ?, ?, 2)
                ON CONFLICT(tag) DO UPDATE SET
                    search_chinese = excluded.search_chinese,
                    definition = excluded.definition,
                    sources = tags.sources | 2
            """, records)
        db.executemany(
            "INSERT INTO aliases (term, tag, priority) VALUES (?, ?, ?)",
            alias_rows(db.execute("SELECT tag, search_chinese, rag_chinese FROM tags")),
        )
        db.execute("CREATE TABLE alias_counts (term TEXT PRIMARY KEY, matches INTEGER NOT NULL) WITHOUT ROWID")
        db.execute("INSERT INTO alias_counts SELECT term, COUNT(*) FROM aliases GROUP BY term")
        stats = dict(zip(
            ("tags", "definitions", "rag_only", "search_only", "shared"),
            db.execute("""
                SELECT COUNT(*), SUM(definition != ''), SUM(sources = 1), SUM(sources = 2), SUM(sources = 3)
                FROM tags
            """).fetchone(),
        ))
        db.executemany("INSERT INTO metadata (name, value) VALUES (?, ?)", stats.items())
    return stats


def lookup_keys(clause: str):
    for run in CHINESE_RUN.findall(clause):
        if not CHINESE.search(run):
            continue
        for start in range(len(run)):
            for end in range(start + 2, min(len(run), start + 18) + 1):
                yield run[start:end]
    for run in ENGLISH_RUN.findall(clause):
        words = run.split()
        for start in range(len(words)):
            for end in range(start + 1, min(len(words), start + 5) + 1):
                term = " ".join(words[start:end])
                if len(term) >= 3 and term not in ENGLISH_STOP:
                    yield term


def pose_matches(clause: str, sitting: bool) -> dict:
    matches = {}
    if "二郎腿" in clause:
        matches["crossed_legs"] = 25
    if ANKLES_CROSSED.search(clause):
        matches["crossed_ankles"] = 52
    if FIGURE_FOUR.search(clause):
        matches["figure_four_sitting"] = 55
    if ANKLE_THIGH.search(clause):
        matches["ankle_crossing_thigh"] = 60
        if sitting:
            matches["figure_four_sitting"] = 55
    return matches


def find_terms(db_path: Path, source: str, notes: str) -> list[dict]:
    ranked = {}
    exact = {}
    excluded = set()
    sitting = "坐" in source + notes or bool(re.search(r"\bsitt?ing\b|\bseated\b", source + notes, re.I))
    for weight, value in ((0, source), (5, notes)):
        # Preserve line boundaries for the positive/negative clauses before normalizing whitespace.
        for clause in CLAUSE_BREAK.split(unicodedata.normalize("NFKC", value).casefold()):
            clause = normalize(clause)
            matches = pose_matches(clause, sitting)
            if NEGATED.search(clause):
                excluded.update(matches)
                continue
            for tag, score in matches.items():
                exact[tag] = max(score + weight, exact.get(tag, 0))
                excluded.discard(tag)
            for term in lookup_keys(clause):
                ranked[term] = max(weight, ranked.get(term, 0))

    if not ranked and not exact:
        return []
    with closing(sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        scores = dict(exact)
        keys = list(ranked)
        for index in range(0, len(keys), 500):
            batch = keys[index:index + 500]
            placeholders = ",".join("?" for _ in batch)
            rows = db.execute(f"""
                SELECT a.term, a.tag, a.priority, ac.matches
                FROM aliases a JOIN alias_counts ac USING (term)
                WHERE a.term IN ({placeholders}) AND ac.matches <= 5
            """, batch)
            for term, tag, priority, count in rows:
                score = len(term) + ranked[term] + priority - count
                if score >= 3:
                    scores[tag] = max(score, scores.get(tag, 0))

        active_poses = exact.keys() - excluded
        if active_poses & {"figure_four_sitting", "crossed_ankles"}:
            excluded.add("crossed_legs")
        if "ankle_crossing_thigh" in active_poses:
            # Short aliases for unrelated tags also occur inside the specific pose.
            excluded.update({"ankle", "object_on_lap"})
        # An incidental alias such as 交叉腿 must not infer a precise pose from generic 二郎腿.
        if "crossed_legs" in exact and not exact.keys() & (POSE_TAGS - {"crossed_legs"}):
            excluded.update(POSE_TAGS - {"crossed_legs"})
        tags = [tag for tag in sorted(scores, key=lambda tag: (-scores[tag], tag)) if tag not in excluded][:8]
        if not tags:
            return []
        records = db.execute(
            f"SELECT tag, search_chinese, rag_chinese, definition FROM tags WHERE tag IN ({','.join('?' for _ in tags)})",
            tags,
        )
        results = {}
        for tag, search, rag, definition in records:
            aliases = list(dict.fromkeys(split_aliases(rag) + split_aliases(search)))
            results[tag] = {"tag": tag, "chinese": "、".join(aliases[:5]), "definition": definition[:360]}
        return [results[tag] for tag in tags if tag in results]


def search_terms(db_path: Path, queries: list[str], *, limit: int = 5) -> list[dict]:
    """Find actual tags for the words and phrases describing one concept."""
    query_keys = {}
    for query in queries:
        key = normalize(query)
        if key in query_keys or not 1 < len(key) <= 120 or key in GENERIC_ALIASES:
            continue
        # Preserve absence explicitly when normalizing natural-language variants.
        alternatives = [
            key.replace("-", " "),
            re.sub(r"^(?:没有|并无|缺少|缺乏|不带|不含)", "无", key),
            re.sub(r"^(?:without|absent) ", "no ", key),
        ]
        query_keys[key] = (query, tuple(dict.fromkeys([key, *alternatives])))
        if len(query_keys) == 32:
            break
    if not query_keys or limit <= 0:
        return []

    keys = list(dict.fromkeys(key for _, variants in query_keys.values() for key in variants))
    placeholders = ",".join("?" for _ in keys)
    with closing(sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        matches_by_key = {}
        rows = db.execute(
            f"""SELECT a.term, t.tag, t.search_chinese, t.rag_chinese
                FROM aliases a JOIN tags t USING (tag)
                WHERE a.term IN ({placeholders})""",
            keys,
        )
        for key, tag, search, rag in rows:
            search_aliases = [normalize(value) for value in split_aliases(search)]
            rag_aliases = [normalize(value) for value in split_aliases(rag)]
            if key == normalize(tag):
                strength = 4
            elif key in search_aliases[:1] or (key in rag_aliases[:1] and key in search_aliases):
                strength = 3
            elif key in rag_aliases[:1]:
                strength = 2
            else:
                # The source tables include related concepts among the secondary aliases.
                continue
            best, tags = matches_by_key.get(key, (0, []))
            if strength > best:
                matches_by_key[key] = (strength, [tag])
            elif strength == best:
                tags.append(tag)

        for key in keys:
            if key in NOVELAI_TAGS and key not in matches_by_key:
                matches_by_key[key] = (4, [key])

        strengths = {}
        matched = {}
        for key, (query, variants) in query_keys.items():
            strength, tags = next(
                (matches_by_key[variant] for variant in variants if variant in matches_by_key),
                (0, []),
            )
            if not tags and not NEGATED.search(key) and not re.search(
                r"不用|不做|\b(?:not|no|without|avoid)\b", key
            ):
                poses = pose_matches(key, "坐" in key or bool(re.search(r"\bsitt?ing\b|\bseated\b", key)))
                if re.search(
                    r"\bankle\s+(?:rest(?:ing|s)?\s+|placed\s+|crossed\s+)?"
                    r"(?:on|over|across)\s+(?:the\s+)?(?:opposite\s+|other\s+)?thigh\b",
                    key,
                ):
                    poses["ankle_crossing_thigh"] = 60
                if poses.keys() & (POSE_TAGS - {"crossed_legs"}):
                    poses.pop("crossed_legs", None)
                tags = sorted(poses, key=poses.get, reverse=True)
                strength = 1
            for tag in tags:
                strengths[tag] = max(strength, strengths.get(tag, 0))
                matched.setdefault(tag, []).append(query)

        if not strengths:
            return []
        canonical_queries = {
            query for tag, strength in strengths.items() if strength == 4 for query in matched[tag]
        }
        tags = sorted(
            (tag for tag, strength in strengths.items()
             if strength == 4 or not canonical_queries.issuperset(matched[tag])),
            key=lambda tag: (-strengths[tag], -len(matched[tag]), tag),
        )
        records = db.execute(
            f"SELECT tag, search_chinese, rag_chinese, definition FROM tags WHERE tag IN ({','.join('?' for _ in tags)})",
            tags,
        )
        results = {}
        for tag, search, rag, definition in records:
            labels = dict.fromkeys(split_aliases(search)[:1] + split_aliases(rag)[:1])
            results[tag] = {
                "tag": tag,
                "chinese": "、".join(labels),
                "definition": definition[:360],
                "matched": matched[tag],
            }
        for tag in tags:
            if tag in NOVELAI_TAGS and tag not in results:
                chinese, definition = NOVELAI_TAGS[tag]
                results[tag] = {"tag": tag, "chinese": chinese, "definition": definition, "matched": matched[tag]}
        return [results[tag] for tag in tags if tag in results][:limit]


def alias_matches(db, words):
    """Read bounded alias lookups from the existing SQLite primary key."""
    terms = list(dict.fromkeys(words))
    for start in range(0, len(terms), 400):
        batch = terms[start:start + 400]
        placeholders = ",".join("?" for _ in batch)
        yield from db.execute(f"""
            SELECT a.term, t.tag, t.search_chinese, t.rag_chinese, t.definition
            FROM aliases a JOIN tags t USING (tag)
            WHERE a.term IN ({placeholders})
        """, batch)


def primary_aliases(search: str, rag: str) -> list[str]:
    return list(dict.fromkeys(split_aliases(search)[:1] + split_aliases(rag)[:1]))


def candidate_record(tag, search, rag, definition, matches, retrieval):
    return {
        "tag": tag, "chinese": "、".join(primary_aliases(search, rag)),
        "definition": definition[:360], "matched": list(dict.fromkeys(matches)),
        "retrieval": retrieval,
    }


def identity_labels(tag: str, search: str, rag: str, *, base: bool) -> set[str]:
    labels = {normalize(tag), *map(normalize, primary_aliases(search, rag))}
    if base:
        if match := QUALIFIED_CHARACTER.fullmatch(tag):
            labels.add(normalize(match[1]))
        # These are the leading names, not the profession, setting or related characters.
        for label in primary_aliases(search, rag):
            head = re.split(r"[(（]|\s*-", label, maxsplit=1)[0].strip()
            if CHINESE.search(head):
                labels.add(normalize(head))
        if tag == "ayanami_rei" or (match and match[1] == "ayanami"):
            labels.update(AYANAMI_NAMES)
    return {label for label in labels if len(label) >= 2 and label not in GENERIC_ALIASES
            and label not in GENERIC_IDENTITY_NAMES}


@lru_cache(maxsize=2)
def character_index(db_path: Path, _modified: int) -> tuple[dict, dict, dict, dict]:
    """Use qualified, described identities without relying on a missing category column."""
    with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)) as db:
        marks = ",".join("?" for _ in KNOWN_CHARACTER_SERIES)
        records = list(db.execute(f"""
            SELECT tag, search_chinese, rag_chinese, substr(definition, 1, 150)
            FROM tags
            WHERE (instr(tag, '_(') > 0 AND substr(tag, -1) = ')')
               OR (definition != '' AND instr(substr(definition, 1, 90), '角色') > 0)
               OR tag IN ({marks})
        """, tuple(KNOWN_CHARACTER_SERIES)))
        namespaces = sorted({*KNOWN_CHARACTER_SERIES.values(), *(
            SERIES_TAG_ALIASES.get(match[2], match[2]) for tag, *_ in records
            if (match := QUALIFIED_CHARACTER.fullmatch(tag)) and not match[3]
        )})
        namespace_labels = {}
        for start in range(0, len(namespaces), 400):
            batch = namespaces[start:start + 400]
            marks = ",".join("?" for _ in batch)
            for tag, search, rag in db.execute(
                f"SELECT tag, search_chinese, rag_chinese FROM tags WHERE tag IN ({marks})", batch
            ):
                namespace_labels[tag] = {normalize(tag), *map(normalize, primary_aliases(search, rag))}
        for alias, tag in SERIES_TAG_ALIASES.items():
            if tag in namespace_labels:
                namespace_labels[tag].add(normalize(alias))
        if "azur_lane" in namespace_labels:
            namespace_labels["azur_lane"].add("碧藍航線")
        if "kantai_collection" in namespace_labels:
            namespace_labels["kantai_collection"].difference_update({"艦娘", "舰娘"})
            namespace_labels["kantai_collection"].update({"艦隊收藏", "舰队collection", "艦隊collection"})

    bases = {}
    for tag, search, rag, definition in records:
        known_series = KNOWN_CHARACTER_SERIES.get(tag)
        if known_series in namespace_labels:
            bases[tag] = known_series
            continue
        parsed = QUALIFIED_CHARACTER.fullmatch(tag)
        series = SERIES_TAG_ALIASES.get(parsed[2], parsed[2]) if parsed else ''
        first_sentence = re.split(r"[。；]", definition, maxsplit=1)[0]
        fleet_character = (parsed and series in FLEET_SERIES and
                           bool(FLEET_PERSONIFICATION.search(first_sentence)))
        if not (CHARACTER_DESCRIPTION.search(definition[:100]) or fleet_character):
            continue
        if NON_CHARACTER_DESCRIPTION.search(first_sentence + "。"):
            continue
        if parsed and (parsed[3] or series not in namespace_labels):
            continue
        if not (search or rag):
            continue
        if not parsed and not any(
            len(label) > 2 and definition.startswith((label + "是", label + "为"))
            for label in primary_aliases(search, rag)
        ):
            continue
        bases[tag] = series

    for tag in tuple(bases):
        if (parsed := QUALIFIED_CHARACTER.fullmatch(tag)) and parsed[1] in bases:
            del bases[tag]

    known = {tag: (True, namespace) for tag, namespace in bases.items()}
    by_name = {}
    variants = {}
    for tag, search, rag, _ in records:
        if tag not in bases:
            parsed = QUALIFIED_CHARACTER.fullmatch(tag)
            if not parsed:
                continue
            # Both name_(costume)_(series) and name_(series)_(cosplay) occur.
            qualifiers = [parsed[2], *re.findall(r"_\(([^()]+)\)", parsed[3])]
            parent_tags = [f"{parsed[1]}_({name})" for name in qualifiers] if parsed[3] else []
            base = next((parent for parent in (parsed[1], *parent_tags) if parent in bases), None)
            if not base:
                continue
            known[tag] = (False, bases[base])
            variants.setdefault(base, []).append(tag)
        for label in identity_labels(tag, search, rag, base=tag in bases):
            by_name.setdefault(label, []).append(tag)
    return known, by_name, variants, {series: namespace_labels[series] for series in set(bases.values()) if series}


def indexed_characters(db_path: Path) -> tuple[dict, dict, dict, dict]:
    absolute = db_path.resolve()
    return character_index(absolute, absolute.stat().st_mtime_ns)


def known_character_tag(db_path: Path, tag: str) -> bool:
    """Return whether a candidate is a character identity or a recognized variant."""
    known, _, _, _ = indexed_characters(db_path)
    return tag in known


def literal_pattern(label: str) -> str:
    literal = re.escape(label)
    return rf"(?<![a-z0-9]){literal}(?![a-z0-9])" if label.isascii() else literal


def excluded_series_tag(db_path: Path, tag: str, text: str) -> bool:
    """A negated or purely incidental work mention cannot anchor the scene's series."""
    _, _, _, namespaces = indexed_characters(db_path)
    labels = namespaces.get(tag)
    if not labels:
        return False
    work = re.compile('|'.join(map(literal_pattern, sorted(labels))))
    if not work.search(normalize(text)):
        return False
    return not any(work.search(normalize(clause)) and not DETACHED_WORK_REFERENCE.search(clause)
                   for clause in positive_identity_clauses(text))


def qualifying_work(clauses: list[str], labels: set[str], name: str, *, alone: bool) -> bool:
    for label in labels:
        series = literal_pattern(label)
        subject = literal_pattern(name)
        for clause in clauses:
            if DETACHED_WORK_REFERENCE.search(clause) or not re.search(series, clause):
                continue
            if clause.strip(" 《》『』「」【】()[]\"'") == label:
                return True
            if re.search(
                rf"{subject}\s*(?:\(\s*{series}\s*\)|(?:是)?(?:来自|出自)\s*《?{series}|\s+from\s+{series})"
                rf"|{series}》?\s*(?:的|中的|中登场的|'s)\s*{subject}", clause,
            ):
                return True
            if alone and re.match(rf"(?:角色(?:来自|出自)|[她他](?:是)?(?:来自|出自)|作品\s*[:：是为]?|series\s*:|work\s*:)\s*《?{series}", clause):
                return True
    return False


def character_gender(definition: str) -> str | None:
    pronouns = re.findall(
        r"(?:^|[。！？；])\s*([她他])(?:们)?(?:是|的|拥有|有|穿|在|可|曾|最|一|通常|经常|性格)", definition[:240],
    )
    if set(pronouns) == {"她"}:
        return "female"
    if set(pronouns) == {"他"}:
        return "male"
    return None


def character_candidates(db_path: Path, queries: list[str], limit: int, *, source=False, context=None) -> list[dict]:
    if not queries or limit <= 0:
        return []
    db_path = db_path.resolve()
    known, by_name, variants, namespace_labels = indexed_characters(db_path)
    matched = {}
    exact_queries = {}
    positive = [clause for clause in positive_identity_clauses(
        context if context is not None else "，".join(queries)
    ) if not DETACHED_WORK_REFERENCE.search(clause)]
    clauses = list(map(normalize, positive))
    literal_names = {normalize(name): name for name in literal_character_names("，".join(positive), by_name)}
    series_hints = {}
    for query in queries:
        key = normalize(query)
        exact_queries.setdefault(key, query)
        if not any(known[tag][0] for tag in by_name.get(key, ())):
            for name in literal_character_names(query, by_name):
                exact_queries.setdefault(normalize(name), name)
    work_names = {label for labels in namespace_labels.values() for label in labels}
    if context is not None:
        requested = {tag for key in exact_queries for tag in by_name.get(key, ())}
        for key, name in literal_names.items():
            if requested.intersection(by_name[key]):
                exact_queries.setdefault(key, name)
        for key in exact_queries:
            if any(re.search(literal_pattern(key), clause) for clause in clauses):
                literal_names.setdefault(key, exact_queries[key])
    alone = len(literal_names.keys() - work_names) <= 1
    with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)) as db:
        regular_aliases = {alias for alias, tag, search, _, _ in alias_matches(db, exact_queries)
                           if tag not in known and (normalize(tag) == alias or
                                                   alias in map(normalize, split_aliases(search)[:1]))}
        for query, original in exact_queries.items():
            hits = by_name.get(query, ())
            if query in work_names and not any(known[tag][0] for tag in hits):
                continue
            hinted = []
            for tag in hits:
                series = known[tag][1]
                hint_key = series, query
                if series and hint_key not in series_hints:
                    series_hints[hint_key] = qualifying_work(clauses, namespace_labels[series], query, alone=alone)
                if series_hints.get(hint_key):
                    hinted.append(tag)
            if hinted and any(known[tag][0] for tag in hinted):
                hits = hinted
            base_hits = [tag for tag in hits if known[tag][0]]
            safe = (len(base_hits) == 1 and (query not in regular_aliases or bool(hinted)) and
                    (context is None or query in literal_names))
            if source and query in regular_aliases and not hinted:
                continue
            for tag in hits:
                is_base = known[tag][0]
                if source and not is_base:
                    continue
                pair = matched.setdefault(tag, ([], False, True))
                pair[0].append(original)
                matched[tag] = (pair[0], pair[1] or (safe and is_base), True)
                if is_base and safe and not source:
                    for variant in variants.get(tag, ())[:6]:
                        bundle = matched.setdefault(variant, ([], False, False))
                        bundle[0].append(original)
        if not matched:
            return []
        tags = sorted(matched, key=lambda tag: (
            not known[tag][0], not matched[tag][1], not matched[tag][2],
            0 if source else -len(matched[tag][0]),
        ))[:limit]
        marks = ",".join("?" for _ in tags)
        rows = {row[0]: row for row in db.execute(
            f"SELECT tag, search_chinese, rag_chinese, definition FROM tags WHERE tag IN ({marks})", tags
        )}
    found = []
    for tag in tags:
        if tag not in rows:
            continue
        hits, safe, direct = matched[tag]
        is_base, series = known[tag]
        origin = "source" if source else "exact" if direct else "combination"
        result = candidate_record(*rows[tag], hits, origin)
        result.update(character_base=is_base, identity_exact=safe)
        if is_base and (gender := character_gender(rows[tag][3])):
            result["character_gender"] = gender
        if series:
            result["series_tag"] = series
        found.append(result)
    return found


def search_characters(db_path: Path, queries: list[str], *, limit: int = 6, context: str | None = None) -> list[dict]:
    """Find canonical identities and variants using a character-specific alias layer."""
    return character_candidates(db_path, queries[:32], limit, context=context)


def positive_identity_clauses(text: str):
    for clause in re.split(CLAUSE_BREAK.pattern + "|，", text[:6000]):
        if not (NEGATED.search(clause) or re.search(r"\b(?:no|not|without|exclude|avoid)\b", clause, re.IGNORECASE)):
            yield clause


def literal_character_names(text: str, names: dict):
    for clause in positive_identity_clauses(text):
        for match in re.finditer(r"\b[a-z0-9][a-z0-9_'’-]*(?:[_ ]*\([^()\n]+\)){1,3}", clause, re.I):
            if normalize(match.group()) in names:
                yield match.group()
        for match in CHINESE_RUN.finditer(clause):
            piece = match.group()
            start = 0
            while start < len(piece):
                samples = [piece[start:end] for end in range(min(len(piece), start + 16), start + 1, -1)]
                if literal := next((value for value in samples if normalize(value) in names), ''):
                    yield literal
                start += len(literal) or 1
        for match in re.finditer(r"\b[A-Z][a-z0-9'’-]{3,}(?:[ _-][A-Z][a-z0-9'’-]+){0,3}", clause):
            tokens = match.group().split()
            for start in range(len(tokens)):
                for end in range(len(tokens), start, -1):
                    literal = " ".join(tokens[start:end])
                    if normalize(literal) in names:
                        yield literal
                        break


def find_source_characters(db_path: Path, text: str, *, limit: int = 8) -> list[dict]:
    """Recover character candidates present in the source and resolve them with named works."""
    if not text or limit <= 0:
        return []
    absolute_path = db_path.resolve()
    _, names, _, _ = indexed_characters(absolute_path)
    context = "，".join(clause for clause in positive_identity_clauses(text) if not DETACHED_WORK_REFERENCE.search(clause))
    evidence = list(dict.fromkeys(literal_character_names(context, names)))[:96]
    return character_candidates(absolute_path, evidence, limit, source=True, context=context)


def find_source_terms(db_path: Path, text: str, *, limit: int = 12) -> list[dict]:
    """Rescue unambiguous primary Chinese names nested in raw positive clauses.

    Longest matches occupy their text span first, so 假阴茎 or 阴茎环 alone do not
    imply a separate 阴茎. Other occurrences of the shorter alias remain eligible.
    """
    if limit <= 0:
        return []
    spans = {}
    for clause_index, clause in enumerate(CLAUSE_BREAK.split(unicodedata.normalize("NFKC", text).casefold())):
        if NEGATED.search(clause):
            continue
        for run in CHINESE_RUN.finditer(clause):
            for left in range(run.start(), run.end() - 1):
                for right in range(left + 2, min(run.end(), left + 12) + 1):
                    alias = clause[left:right]
                    if CHINESE.search(alias) and alias not in SOURCE_ALIAS_STOP:
                        spans.setdefault(alias, []).append((clause_index, left, right))
    if not spans:
        return []

    with closing(sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        matches = {}
        for alias, tag, search, rag, definition in alias_matches(db, spans):
            source_labels = [list(map(normalize, split_aliases(value))) for value in (search, rag)]
            primary = sum(alias in labels[:1] for labels in source_labels)
            if not primary:
                continue
            if len(alias) == 2 and not search and not definition:
                continue
            corroboration = sum(alias in labels for labels in source_labels)
            rank = (-primary, -corroboration, not (search and rag), not definition, len(tag), tag)
            matches.setdefault(alias, []).append((rank, tag, search, rag, definition))

    ranked = []
    for alias, records in matches.items():
        rank, tag, search, rag, definition = min(records)
        for clause_index, left, right in spans[alias]:
            ranked.append((-(right - left), rank, clause_index, left, right, alias,
                           tag, search, rag, definition))

    occupied = set()
    position_anchors = set()
    found = {}
    for _, _, clause_index, left, right, alias, tag, search, rag, definition in sorted(ranked):
        span = {(clause_index, offset) for offset in range(left, right)}
        if occupied.intersection(span):
            if (clause_index, right) not in position_anchors:
                continue
            position_anchors.remove((clause_index, right))
        occupied.update(span)
        if alias[-1] in LOCATION_SUFFIXES:
            position_anchors.add((clause_index, right - 1))
        if tag in found:
            if alias not in found[tag]["matched"]:
                found[tag]["matched"].append(alias)
        elif len(found) < limit:
            found[tag] = candidate_record(tag, search, rag, definition, [alias], "source")
    return list(found.values())


def canonical_words(text: str) -> tuple[str, ...]:
    words = TAG_WORD.findall(normalize(text).replace("strap-on", "strapon").replace("strap on", "strapon"))
    return tuple(RELATED_WORD_FORMS.get(word, word) for word in words)


def relation_profiles(db, anchors: list[list[str]]):
    profiles = []
    prefixes = []
    for group in anchors[:4]:
        probes = [probe for probe in group[:6] if 1 < len(probe) <= 80]
        aliases = {}
        for alias, tag, search, rag, _ in alias_matches(db, map(normalize, probes)):
            if alias in {normalize(label) for label in primary_aliases(search, rag)}:
                aliases.setdefault(alias, []).append(tag)
        profile = {}
        for priority, probe in enumerate(probes):
            variants = [probe, *aliases.get(normalize(probe), [])[:5]]
            for variant in variants:
                key = canonical_words(variant)
                if not key or CHINESE.search(variant) or len(key) > 4 or all(word in COMPOSITION_STOP for word in key):
                    continue
                profile.setdefault(key, (priority, probe))
                prefixes.append(TAG_WORD.search(normalize(variant)).group())
        if ("insertion",) in profile:
            profile.setdefault(("in",), profile[("insertion",)])
            prefixes.extend(("insert", "insertion", "penetration"))
        if ("vagina",) in profile:
            prefixes.extend(("vagina", "vaginal", "pussy"))
        if any(key[:1] == ("strapon",) for key in profile):
            prefixes.extend(("strap", "strapon"))
        if profile:
            profiles.append(profile)
    return profiles, list(dict.fromkeys(prefixes))[:24]


def relation_support(words, profiles):
    matches = []
    for role, profile in enumerate(profiles):
        for key, (priority, probe) in profile.items():
            for start in range(len(words) - len(key) + 1):
                if words[start:start + len(key)] == key:
                    matches.append((key == ("in",), -len(key), priority, role, start, probe))
    roles = {}
    occupied = set()
    weak_location = False
    alias_cost = 0
    for weak, size, priority, role, start, probe in sorted(matches):
        span = set(range(start, start - size))
        if role in roles or occupied.intersection(span):
            continue
        roles[role] = probe
        occupied.update(span)
        weak_location |= weak
        alias_cost += priority
    if len(roles) < (3 if weak_location else 2):
        return None
    return (weak_location, -len(roles), len(words) - len(occupied), alias_cost), list(roles.values())


def search_relations(db_path: Path, anchors: list[list[str]], limit: int) -> list[dict]:
    with closing(sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        profiles, prefixes = relation_profiles(db, anchors)
        if len(profiles) < 2:
            return []
        seen = set()
        ranked = []
        for prefix in prefixes:
            # The literal prefix lets SQLite use its primary key index.
            rows = db.execute("SELECT tag FROM tags WHERE tag GLOB ? LIMIT 240", (f"{prefix}[_-]*",))
            for (tag,) in rows:
                if tag in seen:
                    continue
                seen.add(tag)
                support = relation_support(canonical_words(tag), profiles)
                if support:
                    rank, matches = support
                    ranked.append((rank, tag, matches))
        preferred, weaker = [], []
        for result in sorted(ranked):
            (weaker if result[0][0] else preferred).append(result)
        prioritized = preferred[:3] + weaker[:2] + preferred[3:] + weaker[2:]
        found = []
        for _, tag, matches in prioritized[:limit]:
            row = db.execute("SELECT search_chinese, rag_chinese, definition FROM tags WHERE tag = ?", (tag,)).fetchone()
            found.append(candidate_record(tag, *row, matches, "combination"))
        return found


def find_english_components(db_path: Path, queries: list[str], limit: int, *, min_words: int = 1) -> list[dict]:
    spans = set()
    for query in queries[:8]:
        for run in ENGLISH_RUN.findall(normalize(query)):
            words = run.split()
            for start, word in enumerate(words):
                if word in COMPOSITION_STOP:
                    continue
                for end in range(start + min_words, min(start + 4, len(words)) + 1):
                    if words[end - 1] not in COMPOSITION_STOP and end - start < len(words):
                        term = " ".join(words[start:end])
                        if len(term) >= 4:
                            spans.add(term)
    if not spans:
        return []
    with closing(sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        records = [
            candidate_record(tag, search, rag, definition, [term], "source")
            for term, tag, search, rag, definition in alias_matches(db, sorted(spans))
            if normalize(tag) == term
        ]
    return sorted(records, key=lambda row: (-len(row["matched"][0]), row["tag"]))[:limit]


def search_layered(db_path: Path, queries: list[str], anchors: list[list[str]], *, limit: int = 8) -> list[dict]:
    """Find exact phrases, component terms and independently supported relations.

    Anchors are separate semantic roles, with each inner list holding aliases
    for one role. A related tag is still a candidate, never an automatic choice.
    """
    if limit <= 0:
        return []
    exact = search_terms(db_path, queries, limit=limit)
    for candidate in exact:
        candidate["retrieval"] = "exact"
    roles = search_terms(db_path, [word for group in anchors[:4] for word in group[:6]], limit=limit)
    for candidate in roles:
        candidate["retrieval"] = "exact"
    combined = search_relations(db_path, anchors, limit) if len(anchors) >= 2 else []
    components = find_source_terms(db_path, "，".join(queries[:12]), limit=limit)
    covered_queries = {query for candidate in exact for query in candidate["matched"]}
    english_components = find_english_components(
        db_path, [query for query in queries if query not in covered_queries], limit,
        min_words=2 if exact or roles or components else 1,
    )
    canonical = [candidate for candidate in exact
                 if any(normalize(query) == normalize(candidate["tag"]) for query in candidate["matched"])]
    candidates = {}
    # Keep explicit canonical queries ahead of matches inferred from components or relationships.
    for candidate in [*canonical, *exact[:2], *combined[:5], *english_components,
                      *roles, *components, *exact[2:], *combined[5:]]:
        if candidate["tag"] in candidates:
            existing = candidates[candidate["tag"]]
            existing["matched"] = list(dict.fromkeys(existing["matched"] + candidate["matched"]))
        elif len(candidates) < limit:
            candidates[candidate["tag"]] = candidate
    return list(candidates.values())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Build the SQLite bilingual glossary from its two source tables.")
    parser.add_argument("csv", type=Path)
    parser.add_argument("xlsx", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(json.dumps(build_lexicon(args.csv, args.xlsx, args.output), ensure_ascii=False))
