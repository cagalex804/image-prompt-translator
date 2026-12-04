import re
import unicodedata


ROLE_ORDER = {
    role: rank for rank, role in enumerate((
        'count', 'character', 'identity', 'composition', 'pose', 'expression',
        'content', 'apparel', 'setting', 'lighting', 'detail',
    ))
}
REQUIRED_ROLES = {'count', 'character', 'identity'}
IDENTITY_TAGS = {'futanari', 'no_testicles'}
PERSON_COUNT = re.compile(r'(?:[1-6]\+?(?:girls?|boys?|others?)|multiple_(?:girls|boys|others))\Z')
_DIGITS = '零一二三四五六七八九'
_NUMBER = r'(?:[1-9]\d{0,2}|[一二两三四五六七八九十]{1,3})'
_RATIO = re.compile(rf'(?<![\d比:])(?P<w>{_NUMBER})\s*(?::|比)\s*(?P<h>{_NUMBER})(?![\d比:])')
_LAYOUT = re.compile(r'画幅|画布|宽高|长宽|比例|竖幅|横幅|竖构图|横构图|竖版|横版|aspect\s+ratio|portrait|landscape|square', re.I)
_APPROX = re.compile(r'(?:约|大约|大概|近似|approximately|approx\.?|about|roughly)\s*$', re.I)
_CLAUSES = re.compile(r'[，,。.;；!?！？\n]+|而是')
_BEFORE_EXCLUSION = re.compile(r'不是|并非|而非|不要|不需要|不得|别(?:画|用|放|出现)|排除|没有|避免|without|\bno\b|(?:不|没|未|别)\s*$', re.I)
_COUNT_TOKEN = re.compile(r'(?<![a-z0-9_])(?:[1-6]\+?(?:girls?|boys?|others?)|multiple_(?:girls|boys|others))(?![a-z0-9_])', re.I)
_COUNT_CN = re.compile(r'(?<![另第\d])(?P<n>[一二两三四五六1-6])\s*(?:个|位|名|对)?(?P<g>女性|女生|女孩|女人|女王|少女|女子|女角色|男性|男生|男孩|男人|男子|男角色)')
_QUEEN = re.compile(r'[一1](?:个|位|名)?[^，。\n ]{0,5}扶[她他][^，。\n ]{0,5}女王')
_DOUBLE = re.compile(r'双人|两人|二人|两张脸|[两二2](?:个|名|位)(?:人|人物|角色)')
_FUTA = re.compile(r'扶她|扶他|\bfutanari\b', re.I)
_NO_TESTICLES = re.compile(r'无(?:任何)?睾丸|没有睾丸|不带睾丸|\b(?:no[ _]|without )testicles\b', re.I)
_HAS_TESTICLES = re.compile(r'(?<!没)(?:要有|确有|带有|有|保留|画出)睾丸|\bwith testicles\b', re.I)
_STAMP_LAYOUT = re.compile(r'像(?:是)?(?:一[张枚])?[^，。；\n]{0,10}邮票|邮票(?:风格|造型|构图|形|式)|画成(?:一[张枚])?邮票|\bpostage[ -]stamp[ _-]style\b', re.I)
_STAMP_OBJECT = re.compile(r'(?:有|拿着|贴着|粘着|拿出|有一张|有一枚)邮票|\b(?:holding|affixed|attached) (?:a )?postage[ -]stamp\b', re.I)
_WHITE_BORDER = re.compile(r'(?:暖|米|纯)?白色[^，。；\n]{0,9}(?:宽边|边框|齿边)|\bwhite (?:border|frame)\b', re.I)
_ANKLE_ON_KNEE = re.compile(r'(?:脚踝|足踝|脚腕|小腿)[^，。；\n]{0,8}[搭放搁架倚][^，。；\n]{0,5}(?:另一(?:条)?腿(?:的)?|对侧(?:的)?|另一(?:边|侧)(?:的)?)膝盖')
_ANKLE_ON_THIGH = re.compile(r'(?:脚踝|足踝|脚腕)[^，。；\n]{0,8}[搭放搁架倚][^，。；\n]{0,5}(?:另一(?:条)?腿(?:的)?|对侧(?:的)?|另一(?:边|侧)(?:的)?)?大腿')
_ANKLE_PHRASE = r'(\b(?:ankle|shin)\b[^.;!?\n]{0,38}?\b(?:on|over|across)\s+)'
_EN_THIGH = r'(?:the|her|his|their)\s+(?:opposite|other)\s+thigh\b'
_EN_KNEE = r'(?:the|her|his|their)\s+(?:(?:opposite|other)\s+knee|knee of (?:the|her|his|their) (?:opposite|other) leg)\b'
_POV = re.compile(r'第一(?:人称|视角)(?:视角)?|镜头的手|\bfirst[- ]person(?: view)?\b', re.I)
_POV_HAND = re.compile(r'(?:观[者众]|镜头|第一人称|第一视角|视角人物)(?:的)?[^，,。；;\n]{0,13}?(?:[左右]手|手部|双手|只手|只露手|的手)|\bviewer[’\']s\s+(?:(?:left|right)\s+)?hands?\b', re.I)
_ONLY_FEMALE = re.compile(r'唯一(?:完整)?(?:入镜|出镜|可见)?的?(?:女性(?:角色)?|女孩|少女|女子)|仅有一(?:位|名|个)?(?:女性(?:角色)?|女孩|少女|女子)')
_OTHER_PERSON = re.compile(r'(?:另一(?:个|名|位)|第二(?:个|名|位)|其[他她]|还有|路[人过]|游客|摊主|店员|同伴|身旁的|身边的|旁边的)|多人|众人|人群|朋友|男孩|男性|女生|\b(?:another|second|crowd|bystander|tourist|vendor|companion)\b', re.I)
_FEMALE_CONTEXT = re.compile(r'她|女性|女孩|少女|女子|\b(?:she|her|woman|girl)\b', re.I)
_LOCATION_REQUEST = re.compile(r'\s*(?:(?:标签|tag)\s*[:：]\s*)?(地点|location)\s*', re.I)
_POINTING_WITH_FINGER = re.compile(r'伸(?:出|直)食指[，, ]{0,3}指[向着往]')
_TURNED_HEAD = re.compile(r'(?:扭头|转头)[^，,。；;\n]{0,6}(?:看|望|直视)')
_ADDITIONAL_FEMALE = re.compile(r'(?:另一|第二)(?:位|名|个)(?:完整出镜的(?:女性|女孩|女生|少女|女人)|(?:女性|女孩|女生|少女|女人)(?:角色)?[^，。；\n]{0,8}(?:全身入镜|完整出镜|完全入镜))')

# Small source-grounded safety net for common independent visuals. Longer or
# context-dependent details still go through ordinary concept and candidate selection.
_SCENE_TAGS = (
    ('pose', 'holding_hands', r'[牵拉攥握](?:住|着|起|紧)?[^，,。；;\n]{0,16}?(?:[左右两双只]手|的手)|(?:双手|两只手|双人的手)在[^，,。；;\n]{0,8}交握|手牵手|\bhold(?:ing|s)?\s+hands\b'),
    ('pose', 'pointing', r'(?:[左右]手|用手|抬手|食指)[^，,。；;\n]{0,10}?指[着向往]|\bpoint(?:s|ing)?\s+(?:at|toward|to)\b'),
    ('pose', 'looking_back', r'回身[^，,。；;\n]{0,5}看|回头(?:看|望|越过肩膀(?:看|望))|回眸|回首|(?:向后|向身后)(?:看|望)|\blook(?:s|ing)?\s+back\b'),
    ('pose', 'looking_at_viewer', r'(?:直视|注视|望向|看向|看着|朝着)(?:观[众者]|镜头)(?![的左右前后旁附近])|\blook(?:s|ing)?\s+(?:directly\s+)?at\s+(?:the\s+)?(?:viewer|camera)\b'),
    ('pose', 'walking', r'走在[^，,。；;\n]{0,9}前[方面]|(?:继续|一边)?向前走|正在走路|向前迈步|\bwalk(?:s|ing)?\s+(?:ahead|forward)\b'),
    ('composition', 'from_behind', r'背面四分之三视角|从(?:人物|角色)?背后拍(?:摄)?|从背面(?:看|拍)|\b(?:three[- ]quarter rear view|view from behind)\b'),
    ('composition', 'three_quarter_view', r'四分之三视角|\bthree[- ]quarter (?:rear |front )?(?:view|angle)\b'),
    ('expression', 'smile', r'微笑|露出笑容|面带笑容|嘴角扬起|\bsmil(?:es?|ing)\b'),
    ('expression', 'excited', r'兴奋|\bexcited\b'),
    ('expression', 'raised_eyebrows', r'眉梢抬起|眉毛上扬|挑眉|\braised eyebrows\b'),
    ('apparel', 'sportswear', r'(?:休闲)?运动服|\bsportswear\b'),
    ('apparel', 'short_sleeves', r'短袖|\bshort[- ]sleeved\b'),
    ('apparel', 'blue_shorts', r'(?:深|浅|淡|亮|天)?蓝色的?(?:休闲|运动)?短裤|\b(?:light |dark )?blue (?:athletic |sports )?shorts\b'),
    ('apparel', 'shorts', r'(?:休闲|运动)?短裤|\b(?:athletic |sports )?shorts\b'),
    ('setting', 'amusement_park', r'游乐园|\bamusement park\b'),
    ('setting', 'ferris_wheel', r'摩天轮|\bferris wheel\b'),
    ('setting', 'food_stand', r'小吃摊(?:位)?|食品摊(?:位)?|\b(?:food|snack) stands?\b'),
    ('setting', 'booth_(structure)', r'游戏摊(?:位)?|\bgame booths?\b'),
    ('setting', 'walkway', r'步行道路|步行通道|人行道|\bwalkways?\b'),
    ('setting', 'awning', r'遮阳篷|\bawnings?\b'),
    ('setting', 'clear_sky', r'晴朗的?(?:蓝天|天空|晴空)|万里无云|\bclear (?:blue )?sky\b'),
    ('setting', 'blue_sky', r'蓝天|\bblue sky\b'),
    ('lighting', 'soft_lighting', r'柔和的?(?:阳光|日光|光线|室外光|自然光)|柔和光|\bsoft (?:sunlight|lighting)\b'),
    ('lighting', 'soft_shading', r'阴影过渡柔和|柔和的?明暗过渡|\bsoft shading\b'),
)
_SCENE_PATTERNS = tuple((role, tag, re.compile(pattern, re.I)) for role, tag, pattern in _SCENE_TAGS)


def number(text: str) -> int:
    if text.isdecimal():
        return int(text)
    text = text.replace('两', '二')
    if '十' in text:
        left, _, right = text.partition('十')
        return 10 * (_DIGITS.index(left) if len(left) == 1 and left in _DIGITS else 1) + (
            _DIGITS.index(right) if len(right) == 1 and right in _DIGITS else 0)
    return _DIGITS.index(text) if len(text) == 1 and text in _DIGITS else 0


def request_canvas(source: str, notes: str) -> tuple[dict | None, str]:
    for text in (notes, source):
        normalized = unicodedata.normalize('NFKC', text)
        for match in _RATIO.finditer(normalized):
            before = normalized[max(0, match.start() - 22):match.start()]
            vicinity = before + normalized[match.end():match.end() + 16]
            if normalized.strip() != match.group() and not _LAYOUT.search(vicinity):
                continue
            clause_prefix = _CLAUSES.split(before)[-1]
            if _BEFORE_EXCLUSION.search(clause_prefix):
                continue
            width, height = number(match['w']), number(match['h'])
            if not width or not height:
                continue
            approximate = bool(_APPROX.search(before))
            orientation = 'portrait' if width < height else ('landscape' if width > height else 'square')
            return {'aspect_ratio': f'{width}:{height}', 'orientation': orientation,
                    'approximate': approximate}, match.group()
    return None, ''


def apply_canvas(result: dict, canvas: dict | None) -> dict:
    if canvas is None:
        return result
    result['canvas'] = canvas
    width, height = canvas['aspect_ratio'].split(':')
    expected = re.compile(rf'(?<!\d){width}\s*(?::|-to-)\s*{height}(?!\d)', re.I)
    if not expected.search(result['translation']):
        approximation = 'approximately ' if canvas['approximate'] else ''
        main, separator, inset = result['translation'].partition('\n\n')
        ratio = canvas['aspect_ratio']
        main = f'{main} The image uses {"an" if approximation else "a"} {approximation}{ratio} {canvas["orientation"]} aspect ratio.'
        result['translation'] = main + separator + inset
    return result


def positive_match(pattern: re.Pattern, text: str) -> str:
    for clause in _CLAUSES.split(text):
        for match in pattern.finditer(clause):
            if not _BEFORE_EXCLUSION.search(clause[max(0, match.start() - 18):match.start()]):
                return match.group()
    return ''


def scene_requirements(source: str, notes: str) -> list[tuple[str, str, str]]:
    def evidence_for(pattern: re.Pattern) -> str:
        evidence = positive_match(pattern, notes)
        if evidence or pattern.search(notes):
            return evidence
        return positive_match(pattern, source)

    requirements = []
    hand = evidence_for(_POV_HAND)
    if pov := evidence_for(_POV):
        requirements.append(('composition', pov, 'pov'))
        if hand:
            requirements.append(('composition', hand, 'pov_hands'))
    elif hand and '镜头' not in notes + source:
        # A visible viewer's own hand establishes a first-person view.
        requirements.extend((('composition', hand, 'pov'), ('composition', hand, 'pov_hands')))
    for role, tag, pattern in _SCENE_PATTERNS:
        if tag == 'shorts' and any(tag == 'blue_shorts' for _, _, tag in requirements):
            continue
        if evidence := evidence_for(pattern):
            requirements.append((role, evidence, tag))
    tags = {tag for _, _, tag in requirements}
    excluded = excluded_scene_tags(source, notes)
    if 'pointing' not in tags and 'pointing' not in excluded:
        for text in (notes, source):
            match = _POINTING_WITH_FINGER.search(text)
            if match and not _BEFORE_EXCLUSION.search(text[max(0, match.start() - 10):match.start()]):
                requirements.append(('pose', match.group(), 'pointing'))
                break
    if {'walking', 'looking_at_viewer'} <= tags and 'looking_back' not in tags | excluded:
        if evidence := evidence_for(_TURNED_HEAD):
            requirements.append(('pose', evidence, 'looking_back'))
    for clause in re.split(_CLAUSES.pattern + '|、', notes + '\n' + source):
        if match := _LOCATION_REQUEST.fullmatch(clause):
            requirements.append(('setting', match.group(1), 'location'))
            break
    return requirements


def excluded_scene_tags(source: str, notes: str) -> set[str]:
    excluded = set()
    for _, tag, pattern in _SCENE_PATTERNS:
        text = notes if pattern.search(notes) else source
        if pattern.search(text) and not positive_match(pattern, text):
            excluded.add(tag)
    return excluded


def literal_requirements(source: str, notes: str) -> list[tuple[str, str, str]]:
    """Return (role, exact source phrase, canonical DB tag) for checkable requirements."""
    requirements = []
    for role, token, pattern in (
        ('identity', 'futanari', _FUTA),
        ('identity', 'no_testicles', _NO_TESTICLES),
        ('composition', 'postage_stamp_(medium)', _STAMP_LAYOUT),
        ('content', 'postage_stamp', _STAMP_OBJECT),
        ('composition', 'white_border', _WHITE_BORDER),
    ):
        evidence = positive_match(pattern, notes) or positive_match(pattern, source)
        if token == 'no_testicles' and not positive_match(pattern, notes) and positive_match(_HAS_TESTICLES, notes):
            continue
        if evidence:
            requirements.append((role, evidence, token))
    return requirements


def count_requirements(source: str, notes: str) -> list[tuple[str, str, str]]:
    for text in (notes, source):
        counts = []
        for clause in _CLAUSES.split(text):
            for pattern in (_COUNT_TOKEN, _COUNT_CN, _QUEEN):
                for match in pattern.finditer(clause):
                    if _BEFORE_EXCLUSION.search(clause[max(0, match.start() - 14):match.start()]):
                        continue
                    if pattern is _COUNT_TOKEN:
                        tag = match.group().casefold()
                    elif pattern is _QUEEN:
                        tag = '1girl'
                    else:
                        count = number(match['n'])
                        subject = 'girl' if match['g'][0] in '女少' else 'boy'
                        tag = f'{count}{subject}{"s" if count != 1 else ""}'
                    counts.append(('count', match.group(), tag))
        if counts:
            return counts
    return []


def count_evidence(evidence: str, tag: str, cast_count: int, source: str, notes: str) -> bool:
    if not evidence or not PERSON_COUNT.fullmatch(tag):
        return False
    if any(required == tag for _, _, required in count_requirements(source, notes)):
        return True
    if tag == '1girl' and (only_female_evidence(source, notes) or single_pov_subject(source, notes, cast_count)):
        return True
    # 「双人」 states a count. Identifying the two women also needs visible, named characters and female wording.
    return (tag == '2girls' and cast_count == 2 and bool(_DOUBLE.search(evidence))
            and not re.search(r'男[性孩生人子王]|\b(?:boys?|men|male)\b', source + notes, re.I)
            and bool(re.search(r'她|女性|女孩|女[人子角色]|\b(?:two women|girls)\b', source + notes, re.I)))


def only_female_evidence(source: str, notes: str) -> str:
    return positive_match(_ONLY_FEMALE, notes) or positive_match(_ONLY_FEMALE, source)


def two_female_evidence(source: str, notes: str, cast_count: int, *, named_female: bool = False) -> str:
    if cast_count == 1 and (named_female or _FEMALE_CONTEXT.search(source)):
        return positive_match(_ADDITIONAL_FEMALE, notes) or positive_match(_ADDITIONAL_FEMALE, source)
    return ''


def single_pov_subject(source: str, notes: str, cast_count: int, *, named_female: bool = False) -> str:
    text = f'{notes}\n{source}'
    if cast_count != 1 or _OTHER_PERSON.search(text) or not (named_female or _FEMALE_CONTEXT.search(text)):
        return ''
    return positive_match(_POV_HAND, text)


def double_evidence(text: str) -> str:
    return positive_match(_DOUBLE, text)


def exact_sitting_pose(source: str, notes: str) -> tuple[str, str, str] | None:
    if not re.search(r'坐|\b(?:sitting|seated|sits)\b', source + notes, re.I):
        return None
    for text in (notes, source):
        for pattern, tag in ((_ANKLE_ON_KNEE, 'figure_four_sitting'), (_ANKLE_ON_THIGH, 'ankle_crossing_thigh')):
            if evidence := positive_match(pattern, text):
                return 'pose', evidence, tag
    return None


def apply_sitting_pose(result: dict, source: str, notes: str) -> None:
    pose = exact_sitting_pose(source, notes)
    if pose is None:
        return
    knee = pose[2] == 'figure_four_sitting'
    other = _ANKLE_ON_THIGH if knee else _ANKLE_ON_KNEE
    if positive_match(other, source) or positive_match(other, notes):
        return
    correct = _EN_KNEE if knee else _EN_THIGH
    wrong = _EN_THIGH if knee else _EN_KNEE
    replacement = 'the knee of the opposite leg' if knee else 'the opposite thigh'
    translation = result['translation']
    matches = list(re.finditer(_ANKLE_PHRASE + wrong, translation, re.I))
    if len(matches) == 1 and not re.search(_ANKLE_PHRASE + correct, translation, re.I):
        match = matches[0]
        result['translation'] = translation[:match.start()] + match[1] + replacement + translation[match.end():]


def role_priority(role: str) -> str:
    if role in REQUIRED_ROLES:
        return 'required'
    return 'detail' if role == 'detail' else 'core'
