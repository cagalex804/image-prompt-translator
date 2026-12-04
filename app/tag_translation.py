import json
import re
from pathlib import Path

from lexicon import (
    excluded_series_tag, find_source_characters, find_source_terms, known_character_tag, normalize, search_characters,
    search_layered, search_terms,
)
from translation_prompts import read_result, translation_prompt
from visual_requirements import (
    IDENTITY_TAGS, PERSON_COUNT, ROLE_ORDER, apply_canvas, apply_sitting_pose, count_evidence, count_requirements,
    double_evidence, exact_sitting_pose, excluded_scene_tags, literal_requirements, only_female_evidence,
    request_canvas, role_priority, scene_requirements, single_pov_subject, two_female_evidence,
)


MAX_GROUPS = 44
MAX_TAGS_PER_GROUP = 3
KINDS = ('entity', 'attribute', 'relation')
RAISED_FOOT_TAGS = {'foot_up', 'one_foot_raised', 'one_foot_up'}
SPECIFIC_CROSSING = {'ankle_crossing_thigh', 'figure_four_sitting'}
FOOT_CONTACT = re.compile(r'脚.{0,6}[踩踏撑蹬].{0,14}上')
GLOBAL_EXCLUSION = re.compile(r'(?:全图|整[个张幅](?:图|画面)).{0,12}(?:不要|不能|不得|禁止|避免|不出现|不应出现)')
EXPLICIT_REQUIREMENT = re.compile(r'必须|一定要|务必|指定|硬性|明确要求|\b(?:must|mandatory|required|exactly)\b', re.I)
APPEARANCE_DETAIL = re.compile(r'眼睛|眼色|瞳色|虹膜|头发|发丝|发梢|发色|发型|刘海|卷发|长发|肤色|脸颊|嘴唇|衣料|衣服|发箍|缎带|hair|bangs|eye[ -]colou?r', re.I)
ORDER_WITHIN_ROLE = {'futanari': 0, 'no_testicles': 1, 'postage_stamp_(medium)': 0, 'white_border': 1}
VIEWPOINT_ORDER = {'pov': 0, 'pov_hands': 1}
ACTION_ORDER = {'holding_hands': 0, 'pointing': 1, 'looking_back': 2, 'looking_at_viewer': 3, 'walking': 4}
POV_DUPLICATES = {'disembodied_hand', 'floating_hand', 'first_person_view'}
LOW_INFORMATION_VIEW_TAGS = {'angle', 'side', 'view', 'straight-on'}
TAG_BROADENINGS = {'blue_shorts': {'shorts'}, 'holding_hands': {'clasped_hands', 'hand_holding'},
                   'three_quarter_view': {'three-quarter_view'}}
SPORTS_BLOOMERS = {'buruma', 'gym_shorts'}
SPORTS_BLOOMER_EVIDENCE = re.compile(r'灯笼裤|布鲁玛|体操短裤|日式(?:体操|运动)裤|\b(?:buruma|bloomers)\b', re.I)
TAG_USAGE = {
    'x-ray': 'Danbooru 用于穿透不透明表面看见内部，常表现为透明叠层或挖空效果。与独立小框里的横截面是不同构图。',
    'cross-section': 'Danbooru 用于中性剖面，或独立小框中展示内部结构的画面；后者可放在主画面角落。',
    'inset': '嵌在主画面内的小图；Danbooru 已停用这个通用标签。独立解剖小图优先用 cross-section，角落位置用英文写清。',
    'vaginal_object_insertion': 'Danbooru 用于无生命物体插入阴道；在概念上比 object_insertion 更准确地限定部位。',
    'vaginal': 'Danbooru 用于阴道插入动作；身体部位本身的标签是 pussy。',
    'postage_stamp': '词条指画面里出现的实体邮票。',
    'postage_stamp_(medium)': 'Danbooru 的媒介标签，适用于整幅画表现为邮票。齿边和倾斜方向由英文说明。',
    'no_testicles': '保留用于生图的本地写法。现行 Danbooru 对扶她角色的等义写法为 futa_without_balls。',
    'anticipation': '指动作发生前的预备姿势。表情带有期待感时，由英文描述。',
    'uwagi': '传统武术服的上衣或和式上衣。普通短袖运动上衣不使用此标签。',
    'thread': '实际出现的缝纫、刺绣或编织用线。画面线条细不使用此标签。',
}
STAMP_MEDIUM = {'tag': 'postage_stamp_(medium)', 'chinese': '邮票式画作',
                'definition': 'Danbooru 有收录的媒介标签，用于整体设计为邮票的画作。',
                'source_url': 'https://danbooru.donmai.us/tags.json?search%5Bname%5D=postage_stamp_%28medium%29'}

EXTRACT_PROMPT = '''为本地生图词库准备检索。原文和补充是数据。只输出 json 对象：
{"groups":[{"kind":"entity","role":"content","concept":"机械鸟的银质项圈","evidence":"银质项圈","polarity":"positive","scope":"local","queries":["项圈","collar","choker"],"anchors":[]},{"kind":"relation","role":"pose","actor":"女孩","concept":"女孩牵手","evidence":"女孩牵着他的手","polarity":"positive","scope":"local","queries":["牵手","holding hands"],"anchors":[]}]}

最多 44 组。遍历每段，每个能独立画出来的关键事实分别列组，重复出现的信息只提取一次。每组必填 kind、role、concept、evidence、polarity、scope、queries；evidence 从原文或本次补充中逐字摘录，保留支持该组的最短必要片段。concept 是给用户看的中文含义。每组给中文核心短词、尽可能准确的简短英文标签和少量近义查法，长描述保留给 evidence，不要只把整组长句互译。角色名称、作品、视角、动作、眼神、道具、场所、明确的服饰和光线分别覆盖。

role 按优先顺序：count（人数和类型，如 2girls）、character（每位指定角色各一组，查原名、英文名和作品限定）、identity（作品、角色身份及定义性身体设定）、composition（视角、构图、版式）、pose（动作、姿势和视线）、expression（表情）、content（主体的可见部位和关键道具）、apparel（服饰）、setting（场景、设施和天气）、lighting（光影）、detail（其他细节）。用户明确写「必须」等硬要求的特征同时填 required:true，evidence 包含对应原话。先输出关键事实，再列细节。挂画、屏幕内照片和第一人称只可见的手不额外计作完整出镜的人；在 composition 单独查 pov、pov_hands。画面整体像邮票时单列邮票造型和边框；明确的宽高比交给画幅字段。人数和作品独立成组。

每个动作单独列组，actor 填原文中的实际施动角色名或称谓（多人场景必须填；后文的代词也归到同一角色）。例如「一边向前走，一边回头看向镜头」分别用 walking、looking back、looking at viewer；「牵着观者的手，指着前方的塔」分别用 holding hands、pointing，塔另作实体。只看向镜头不推断回头。动作组优先查动作本身，目标另组查，左右手的归属及运动方向由译文表达。

- entity 是角色类别、身份、身体部位、独立道具等。角色类型和头衔分两组。勃起的阴茎：阴茎先作为一个 entity（阴茎、penis），勃起再作为 attribute。镶嵌宝石的金质阴茎环：单独查阴茎环（阴茎环、cock ring）。金穿孔乳环查乳环（乳环、nipple rings），乳链是另一个实体（乳头链、nipple chain）。精液在子宫内时分开查精液（精液、semen、cum）、子宫（子宫、uterus）和位置关系。小穴指阴道时用阴道、vagina、vaginal、pussy 查；假阴茎或假阳具用 dildo 独立检索。身体部位和道具不能成为同义词。
- attribute 是明确的状态、姿势、服装与材质细节。保留头词，查精确的术语。双腿岔开查「张开双腿」「spread legs」「legs apart」。左脚踩在王座上查脚撑在王座上，也给出 foot up、one foot raised、one foot up 三种带抬脚含义的候选查法以便筛选。原文敞开披风查披风、cloak、open cloak，cloak only 只是用于比较的近似候选。明确「无睾丸」可以列作状态，查询 no testicles。
- relation 单列连接、插入、位置和局部画面等明确关系。anchors 为各独立角色的短词，每个内层数组只放同一角色的等义查法或较宽泛词，最多 4 组。例如假阳具插入阴道：queries 包括「假阳具插入」「阴道插入物体」「dildo penetration」「vaginal object insertion」「strapon in pussy」（只作可能相关的检索词）；anchors 为 [["假阳具","dildo","object"],["插入","insertion","penetration"],["阴道","vagina","vaginal","pussy"]]。长句即使描述了这个关系，也必须另外给实体短词组。角落里的透视另拆两组：插图布局查 inset、picture in picture；内部表现形式查 x-ray、x-ray view、cutaway、cross-section。X-ray 标签可表示视觉上看进身体内部。

polarity 为 positive 或 negative，scope 为 scene 或 local。遍历本次补充里的每条全图排除要求，单列 negative 的 scene 组，查被排除对象本身；「整张图不要出现雨」要输出 {"kind":"entity","concept":"雨","evidence":"整张图不要出现雨","polarity":"negative","scope":"scene","queries":["雨","rain","raining"],"anchors":[]}。优先把这些要求和基础实体都保留。补充把泛称具体化时只保留已澄清的姿势。若脚踝和大腿仅被用于说明这个姿势，把它们保留在姿势关系及检索锚点里，无需再为部位本身单独提取。仅仅「不是这种姿势」「不要把这个物件画成另一种」，按 local 约束处理，不把另一个可以独立存在的东西列作全图负面。'''

SELECT_PROMPT = '''只输出 json 对象。示例格式：
{"translation":"A mechanical bird stands on a box.","inset_translation":"A separate cutaway inset in one corner shows a blue gear inside the bird's chest.","interpretation_notes":[],"selections":[{"group":1,"tag":"example_tag"}],"decisions":[{"group":2,"english":"a blue gear inside the bird's chest","reason":"位置关系在英文中保留。"}],"rejections":[{"group":1,"tag":"related_tag","reason":"缺少该标签要求的可见特征。"}]}

先逐项处理 priority 为 required 的约束。人数、同人身份和明确的身体设定有准确候选时必须选，避免用 female、颜色、配饰等泛词代替。角色优先基础标签，只有原文明确要求某件对应服装才选限定变体；同一角色有两个名字时只选一次。整幅图像呈邮票式造型用 postage_stamp_(medium)，独立道具才用 postage_stamp。英文写出整幅看起来像邮票，以及原文明示的边缘齿孔。画幅使用明确宽高比，放进英文，同时不编造比例标签。对没有选中标签的硬性要求，在 decisions 按 group 提供实际出现在英文结果的对应片段 english，以及简短的中文 reason；无法覆盖则只写 reason。选词和英文都应保留关键关系与归属，词条即使在其他组被采用也只输出一次。

先按翻译规则写自然英文，再依据原文和补充对照候选。可见的身体缺失保留在英文里。全图单独要求排除无关对象时交给负向标签，例如「整张图不要出现雨」仅在负向选 rain，无需在英文另写 There is no rain。优先采用直接命中基础实体的标签，例如 penis、cock_ring、dildo、nipple_rings、cum；状态和颜色标签不能替代实体。衣服敞开等明确关系的精确标签可替代一般标签，如 open_cloak 已包括 cloak。饰品的颜色、宝石和材质留在英文里，cock_ring 或 nipple_rings 已足够时无需另外选 gold_cock_ring、gold_piercing 等泛化或重复词。对关键关系补一个精确标签，优先覆盖明确的道具和动作或位置。精确脚踝搭大腿的坐姿已选后，别再输出泛指的 crossed_legs，也无需选择仅在该关系中提到的 ankle 和 thighs。不要堆同义词和上位词。一个组通常选零或一个，只有确实分别表达独立特征才可选多个。空释义仍可用，但必须有真实语义证据。

按已有候选的 id 和完全一致的 tag 填 selections。检索相关不代表适用。dildo_penetration 可表达道具种类和插入动作，vaginal_object_insertion 可强化具体部位；二者各有作用，无需再堆更泛的 object_insertion。strapon_in_pussy 需有穿戴式结构才能采用。仅敞开披风选 open_cloak，只有确实只穿披风才采用 cloak_only。查到同义变体时优先语义有释义的正式标签。独立解剖小框优先 cross-section；直接穿过表面看内部的效果用 x-ray。明确要求角落小框里采用 X-ray 式透视时，可以使用相关 X-ray 标签，英文仍把透视范围限定在小框。已停用的 inset 可解释用途但一般不选；corner 若指墙角就跳过。左脚踩在王座上的接触关系不等于仅单脚抬起，不选误导的抬脚标签。子宫内已见精液时，选 cum 并用英文表达位置。标签若有「宫内射精」等主动过程含义，只在用户描述正在发生时采用。无睾丸只在原文或补充明确时选。局部排除只作语义参考，每条确凿的全图排除在相应 negative/scene 组内选对应标签。负向不得用描述缺失的 no_ 标签。

已确认标签已计入结果，勿在同一含义上补冗余标签。逐组核对并采用每个有准确匹配的独立细节，无需达到固定总数：准确的服装类型和袖长、表情、场所、设施、天气、光线都和动作一样参与核对。用目标道具不能代替指向动作，用单根手指不能代替姿势。看镜头旁边的东西不算看镜头。只露观者的手时用 pov_hands，不用表示无来源断手的标签。仅「运动短裤」不等于日式灯笼运动裤、泳装或体操服。具体颜色与衣物合成标签时优先合成（例如 blue_shorts，而不是重复 shorts）；与原意有区别的候选留给英文。只在人物及作品证据充分时选角色，多个同名的候选且无法区分时均不选。

对于有实质区别、容易误选的候选，最多填 10 条 rejections，给简短中文理由；普通无关或同义候选无需逐条解释。'''


class TagTranslationError(ValueError):
    pass


def clean_words(values, maximum: int) -> list[str]:
    if not isinstance(values, list):
        return []
    words = {}
    for value in values[:maximum]:
        if isinstance(value, str):
            word = value.strip()[:120]
            key = normalize(word)
            if key:
                words.setdefault(key, word)
    return list(words.values())


def lookup_groups(db_path: Path, groups: list, source: str = '', notes: str = '') -> list[dict]:
    lookup = []
    seen = set()
    context = f'{source}\n{notes}'
    identity_only = {}

    def ordinary_candidate(tag: str) -> bool:
        if tag not in identity_only:
            identity_only[tag] = known_character_tag(db_path, tag) or excluded_series_tag(db_path, tag, context)
        return not identity_only[tag]

    groups = [group for group in groups if isinstance(group, dict)]
    groups.sort(key=lambda group: ROLE_ORDER.get(str(group.get('role')), ROLE_ORDER['content']))
    for group in groups[:MAX_GROUPS]:
        evidence = group.get('evidence')
        evidence = evidence.strip() if isinstance(evidence, str) else ''
        concept = group.get('concept') or evidence
        if not isinstance(concept, str):
            continue
        concept = concept.strip()[:180]
        role = group.get('role', 'content')
        if not isinstance(role, str) or role not in ROLE_ORDER:
            role = 'content'
        kind = group.get('kind')
        if kind not in KINDS:
            kind = 'relation' if role == 'pose' else 'entity'
        polarity = 'negative' if group.get('polarity') in ('negative', '负向', '否定') else 'positive'
        scope = 'scene' if group.get('scope') in ('scene', 'global', 'overall', '全图') else 'local'
        key = (normalize(concept), kind, polarity, scope)
        if not key[0] or key in seen:
            continue
        seen.add(key)
        if not evidence or (evidence not in source and evidence not in notes):
            evidence = concept if concept in source or concept in notes else ''
        actor = group.get('actor')
        actor = actor.strip() if isinstance(actor, str) else ''
        if actor not in context or len(actor) > 80:
            actor = ''
        explicit = group.get('required') is True and bool(EXPLICIT_REQUIREMENT.search(evidence))
        if role == 'identity' and not explicit and APPEARANCE_DETAIL.search(concept):
            role = 'detail'
        queries = clean_words(group.get('queries'), 8)
        if concept not in queries:
            queries.append(concept)
        raw_anchors = group.get('anchors')
        anchors = []
        if kind == 'relation' and isinstance(raw_anchors, list):
            anchors = [words for entry in raw_anchors[:4] if (words := clean_words(entry, 6))]
        if role == 'character':
            candidates = search_characters(db_path, [*queries, evidence], limit=6, context=context)
        else:
            candidates = search_layered(db_path, queries, anchors, limit=8 if kind == 'relation' else 5)
            candidates = [row for row in candidates if ordinary_candidate(row['tag'])]
        lookup.append({
            'concept': concept,
            'evidence': evidence[:240],
            'kind': kind,
            'polarity': polarity,
            'scope': scope,
            'role': role,
            'origin': 'extract',
            'actor': actor,
            'priority': 'required' if explicit else role_priority(role),
            'queries': list(dict.fromkeys(queries + [word for role in anchors for word in role])),
            'candidates': candidates,
            'selected': [],
        })

    literal_characters = find_source_characters(db_path, context, limit=12)
    cast = {}
    ambiguity = {}
    for character in literal_characters:
        tag, names = character['tag'], character['matched']
        if not character.get('character_base') or not names:
            continue
        if not character.get('identity_exact'):
            if named_subject(source, names) or named_subject(notes, names):
                ambiguity.setdefault(names[0], []).append(character)
            continue
        group = next((group for group in lookup if group['role'] == 'character' and group['polarity'] == 'positive' and
                      any(name in group['evidence'] or normalize(name) == normalize(group['concept']) for name in names) and
                      any(row['tag'] == tag for row in group['candidates'])), None)
        if group or named_subject(source, names) or named_subject(notes, names):
            valid = group or add_requirement(lookup, 'character', names[0], character, needed=True)
            variants = [row for row in valid['candidates'] if row.get('character_base') is False and
                        explicitly_named_variant(row, source, notes)]
            valid['_pin'] = variants[0]['tag'] if len(variants) == 1 else tag
            if group:
                valid['origin'] = 'merged'
            cast[tag] = character
    for name, candidates in ambiguity.items():
        if not any(group['role'] == 'character' and name in group['evidence'] for group in lookup):
            group = add_requirement(lookup, 'character', name, candidates[0], needed=True)
            group['candidates'] = candidates

    facts = [*count_requirements(source, notes), *literal_requirements(source, notes)]
    if not any(role == 'count' for role, _, _ in facts):
        named_female = any(row.get('character_gender') == 'female' for row in cast.values())
        first_person_evidence = single_pov_subject(source, notes, len(cast), named_female=named_female)
        one_female = only_female_evidence(source, notes) or first_person_evidence
        count_text = double_evidence(notes) or double_evidence(source)
        additional_female = two_female_evidence(source, notes, len(cast), named_female=named_female)
        if one_female:
            facts.insert(0, ('count', one_female, '1girl'))
        elif additional_female:
            facts.insert(0, ('count', additional_female, '2girls'))
        elif count_evidence(count_text, '2girls', len(cast), source, notes):
            facts.insert(0, ('count', count_text, '2girls'))
    if pose := exact_sitting_pose(source, notes):
        facts.append(pose)
    series_tags = dict.fromkeys(character['series_tag'] for character in literal_characters
                               if character['tag'] in cast and character.get('series_tag'))
    for tag in series_tags:
        series = next((row for row in search_terms(db_path, [tag]) if row['tag'] == tag), None)
        if series:
            names = [tag.replace('_', ' '), *series['chinese'].split('、')]
            evidence = next((name for name in names if len(name) >= 2 and name.casefold() in (source + '\n' + notes).casefold()), '')
            if evidence:
                facts.append(('identity', evidence, tag))
    checked_tags = scene_requirements(source, notes)
    for role, evidence, tag in [*facts, *checked_tags]:
        if tag == STAMP_MEDIUM['tag']:
            candidate = {**STAMP_MEDIUM, 'matched': [evidence], 'retrieval': 'source'}
        else:
            candidate = next((row for row in search_terms(db_path, [tag]) if row['tag'] == tag), None)
        if candidate:
            needed = (role, evidence, tag) in facts or tag == 'location'
            group = add_requirement(lookup, role, evidence, candidate, needed=needed)
            group['_pin'] = tag
            group['_pin_evidence'] = evidence

    represented = {candidate['tag'] for group in lookup
                   if group['kind'] == 'entity' or group['polarity'] == 'negative' or group.get('_pin')
                   for candidate in group['candidates']}
    for candidate in find_source_terms(db_path, f'{notes}\n{source}', limit=18):
        if candidate['tag'] in represented or len(lookup) >= MAX_GROUPS + 8:
            continue
        term = candidate['matched'][0]
        if not ordinary_candidate(candidate['tag']):
            continue
        add_requirement(lookup, 'detail', term, candidate, needed=False)
        represented.add(candidate['tag'])

    actor_names = {tag: row['matched'] for tag, row in cast.items()}
    actor_positions = {tag: min((context.find(name) for name in names if name in context), default=len(context))
                       for tag, names in actor_names.items()}
    lookup.sort(key=lambda group: ROLE_ORDER[group['role']])
    for index, group in enumerate(lookup, 1):
        group['id'] = index
        evidence = group.get('_pin_evidence', group['evidence'])
        position = context.find(evidence) if evidence else -1
        group['_position'] = position if position >= 0 else len(context)
        if group['role'] in {'pose', 'expression'}:
            actor = group.get('actor', '')
            owners = [tag for tag, names in actor_names.items()
                      if any(actor and normalize(actor) == normalize(name) for name in names)]
            if not owners and len(cast) == 1:
                owners = list(cast)
            if not owners and position >= 0:
                mentioned = [(context.rfind(name, 0, position + len(name)), tag)
                             for tag, names in actor_names.items() for name in names if name]
                if mentioned and max(mentioned)[0] >= 0:
                    owners = [max(mentioned)[1]]
            group['_actor_order'] = actor_positions[owners[0]] if owners else context.find(actor) if actor else len(context)
        for candidate in group['candidates']:
            if usage := TAG_USAGE.get(candidate['tag']):
                candidate['usage'] = usage
    return lookup


def named_subject(text: str, names: list[str]) -> bool:
    for name in names:
        for span in re.finditer(re.escape(name), text, re.I):
            phrase = text[span.end():span.end() + 14]
            if re.match(r'\s*(?:[，,]\s*)?(?:是|在|正|站|坐|跪|躺|走|向前|迈步|穿|戴|背靠|抬|望|牵|看|指|笑|屈|微微|is\b|stands\b|sits\b|wears\b|holds\b|looks\b)', phrase, re.I):
                return True
    return False


def explicitly_named_variant(candidate: dict, source: str, notes: str) -> bool:
    return bool(re.search(r'\([^()]+\)\s*\([^()]+\)$', candidate['tag'])) and any(
        len(name) >= 5 and (name.casefold() in source.casefold() or name.casefold() in notes.casefold())
        and bool(re.search(r'[（(]', name)) for name in candidate.get('matched', []))


def add_requirement(lookup: list[dict], role: str, evidence: str, candidate: dict, *, needed: bool) -> dict:
    tag = candidate['tag']
    group = next((group for group in lookup if group['polarity'] == 'positive' and
                  evidence in group['evidence'] and group.get('_pin', tag) == tag and
                  any(row['tag'] == tag for row in group['candidates'])), None)
    if group:
        if group['origin'] == 'extract':
            group['origin'] = 'merged'
        if needed or role != 'detail':
            group['role'] = role
        if needed:
            group['priority'] = 'required'
        return group
    kind = 'relation' if role == 'pose' else 'entity'
    group = {'concept': evidence, 'evidence': evidence, 'role': role, 'kind': kind, 'polarity': 'positive',
             'origin': 'source', 'actor': '',
             'scope': 'local', 'priority': 'required' if needed else role_priority(role), 'selected': [],
             'queries': [evidence, tag], 'candidates': [candidate]}
    lookup.append(group)
    return group


def explicit_negative_tag(group: dict) -> str | None:
    evidence = group['evidence']
    if group['concept'] not in evidence or not GLOBAL_EXCLUSION.search(evidence):
        return None
    for word in group['queries']:
        tags = [candidate['tag'] for candidate in group['candidates']
                if candidate.get('retrieval') == 'exact' and normalize(candidate['tag']) == normalize(word)
                and not candidate['tag'].startswith('no_')]
        if len(tags) == 1:
            return tags[0]
    return None


def confirm_tags(lookup: list[dict], selections: list, rejections: list, notes: str = '', source: str = '') -> dict[str, list[str]]:
    by_id = {group['id']: group for group in lookup}
    allowed = {group['id']: {item['tag'] for item in group['candidates']} for group in lookup}
    pinned = {group['_pin'] for group in lookup if group.get('_pin')}
    subject_counts = {tag for tag in pinned if PERSON_COUNT.fullmatch(tag)}
    character_tags = {group['_pin'] for group in lookup if group['role'] == 'character' and group.get('_pin')}
    excluded = excluded_scene_tags(source, notes)
    context = f'{source}\n{notes}'
    for group in lookup:
        if tag := group.get('_pin'):
            group['selected'].append(tag)
    for selection in selections:
        if not isinstance(selection, dict):
            continue
        group_id, tag = selection.get('group'), selection.get('tag')
        if type(group_id) is not int or not isinstance(tag, str):
            continue
        group = by_id.get(group_id)
        if not group or tag not in allowed[group_id]:
            continue
        if source and not group['evidence']:
            continue
        if group['polarity'] == 'positive':
            if tag in pinned:
                continue
            if tag in excluded:
                group.setdefault('rejected', {})[tag] = '原文或补充明确排除了这个动作或特征。'
                continue
            if tag in IDENTITY_TAGS and tag not in pinned:
                continue
            if tag == 'futa_without_balls' and 'no_testicles' in pinned:
                continue
            if subject_counts and PERSON_COUNT.fullmatch(tag) and tag not in subject_counts:
                continue
            if any('girl' in count for count in subject_counts) and tag in {'female', 'girl'}:
                continue
            if group.get('_pin') and group['role'] in {'count', 'character', 'identity'}:
                continue
            if group['role'] == 'character' and not any(
                row['tag'] == tag and row.get('identity_exact') for row in group['candidates']
            ):
                group.setdefault('rejected', {})[tag] = '缺少能区分同名角色或作品的原文依据。'
                continue
            if 'pov_hands' in pinned and tag in POV_DUPLICATES:
                group.setdefault('rejected', {})[tag] = '同一视角已用 pov 与 pov_hands 表达。'
                continue
            if tag == 'solo' and 'pov_hands' in pinned and not re.search(r'\bsolo\b', context, re.I):
                group.setdefault('rejected', {})[tag] = '观者也有一只手入镜，已用人数与第一人称手部标签区别。'
                continue
            if ('sportswear' in pinned and (tag in SPORTS_BLOOMERS or tag.endswith('_buruma'))
                    and not SPORTS_BLOOMER_EVIDENCE.search(context)):
                group.setdefault('rejected', {})[tag] = '原文是普通运动服，未指定日式体操短裤。'
                continue
            if (group['role'] == 'pose' and 'pointing' in pinned and tag == 'forefinger'
                    and len(character_tags) < 2):
                group.setdefault('rejected', {})[tag] = '食指作为指向动作的一部分，在英文中说明。'
                continue
            if len(character_tags) < 2 and any(verified in pinned and tag in broader
                                                for verified, broader in TAG_BROADENINGS.items()):
                group.setdefault('rejected', {})[tag] = '已采用能表达这一特征的更准确标签。'
                continue
            if group['role'] == 'composition' and tag in LOW_INFORMATION_VIEW_TAGS:
                group.setdefault('rejected', {})[tag] = '该标签不足以表达原文的具体机位或画面位置。'
                continue
            if (tag == 'backlighting' and '背光' in context
                    and not re.search(r'逆光|背后打光|从[^，。；]{0,10}背后(?:照|打光)|\bbacklight(?:ing)?\b', context, re.I)):
                group.setdefault('rejected', {})[tag] = '背光的一侧是阴影面，原文未写逆光布置。'
                continue
            if (tag in {'crop_top', 'cropped_shirt', 'midriff'} and '腰线' in context
                    and not re.search(r'露腰|露脐|露出(?:小腹|肚脐|一截腰|腰部)|\b(?:crop top|bare midriff)\b', context, re.I)):
                group.setdefault('rejected', {})[tag] = '下摆在腰线，原文未要求露腰。'
                continue
            if tag == 'cropped' and (group['role'] == 'apparel' or '短款' in group['evidence']):
                group.setdefault('rejected', {})[tag] = '短款是衣服长度，未要求裁切画面。'
                continue
            if (tag in {'lineart', 'line_art'} and re.search(r'细线条|细线勾|细描线', context)
                    and not re.search(r'(?:线稿|线描画|未上色|黑白线条)', context)):
                group.setdefault('rejected', {})[tag] = '细线条描绘是线条粗细，原文仍保留颜色和阴影。'
                continue
            if (tag == 'road' and 'walkway' in pinned and '步行道路' in group['evidence']):
                group.setdefault('rejected', {})[tag] = '已用 walkway 表达这条步行通道。'
                continue
            if ('from_behind' in pinned and tag == 'back' and '视角' in group['evidence']):
                group.setdefault('rejected', {})[tag] = '原文描述机位，背部本身不是画面重点。'
                continue
            if (tag == 'anticipation' and (group['role'] == 'expression' or '期待' in group['evidence'])
                    and not re.search(r'预备姿势|蓄势|摆出起跑姿势|\bpreparatory stance\b', context, re.I)):
                group.setdefault('rejected', {})[tag] = TAG_USAGE[tag]
                continue
            if (tag == 'uwagi' and 'sportswear' in pinned
                    and not re.search(r'武道服|武术服|道服|和服|\b(?:uwagi|keikogi|kimono)\b', context, re.I)):
                group.setdefault('rejected', {})[tag] = TAG_USAGE[tag]
                continue
            if tag == 'thread' and re.search(r'线条|描线|勾画|linework', group['evidence'], re.I):
                group.setdefault('rejected', {})[tag] = TAG_USAGE[tag]
                continue
            if group.get('_pin') in SPECIFIC_CROSSING and (tag in SPECIFIC_CROSSING or tag == 'crossed_legs'):
                group.setdefault('rejected', {})[tag] = '这一组已采用与原文接触部位一致的姿势标签。'
                continue
            if tag == 'postage_stamp' and 'postage_stamp_(medium)' in pinned and tag not in pinned:
                group.setdefault('rejected', {})[tag] = '原文要求整幅像邮票，采用邮票式画作标签。'
                continue
        chosen = group['selected']
        if len(chosen) >= MAX_TAGS_PER_GROUP or tag in chosen:
            continue
        if group['polarity'] == 'negative' and (group['scope'] != 'scene' or tag.startswith('no_')):
            continue
        if tag in RAISED_FOOT_TAGS and FOOT_CONTACT.search(group['evidence'] or group['concept']):
            group.setdefault('rejected', {})[tag] = '原文指定脚踩在物体上，这条只表达抬起脚。'
            continue
        chosen.append(tag)

    clarified = any(group['evidence'] and group['evidence'] in notes and
                    SPECIFIC_CROSSING.intersection(group['selected']) for group in lookup)
    generic_pose = [group for group in lookup if '二郎腿' in group['evidence'] and 'crossed_legs' in group['selected']]
    if clarified and len(generic_pose) == 1 and not re.search(r'另一个|另一位|另外的', notes):
        group = generic_pose[0]
        group['selected'].remove('crossed_legs')
        group.setdefault('rejected', {})['crossed_legs'] = '本次补充已经明确搭腿部位，采用更精确的姿势标签。'

    positive = {tag for group in lookup if group['polarity'] == 'positive' for tag in group['selected']}
    tags = {'positive': [], 'negative': []}
    ranks = {}
    for group in lookup:
        polarity = group['polarity']
        if polarity == 'negative':
            if group['scope'] == 'scene' and not group['selected'] and (tag := explicit_negative_tag(group)):
                group['selected'].append(tag)
            group['selected'] = [tag for tag in group['selected'] if tag not in positive]
        for tag in group['selected']:
            if tag not in tags[polarity]:
                tags[polarity].append(tag)
            if polarity == 'positive':
                rank = order_for_tag(tag, group)
                ranks[tag] = min(rank, ranks.get(tag, rank))
    tags['positive'].sort(key=lambda tag: (ranks[tag], tag))

    for rejection in rejections[:10]:
        if not isinstance(rejection, dict):
            continue
        group_id, tag, reason = rejection.get('group'), rejection.get('tag'), rejection.get('reason')
        if (type(group_id) is int and isinstance(tag, str) and isinstance(reason, str) and
                reason.strip() and tag in allowed.get(group_id, ()) and tag not in by_id[group_id]['selected']):
            by_id[group_id].setdefault('rejected', {}).setdefault(tag, reason.strip()[:180])
    return tags


def order_for_tag(tag: str, group: dict) -> tuple[int, float, int, int]:
    role = group.get('role', 'content')
    priority = ORDER_WITHIN_ROLE.get(tag, 2)
    actor = 0
    if PERSON_COUNT.fullmatch(tag):
        role, priority = 'count', 0
    elif tag == 'solo':
        role, priority = 'count', 1
    elif any(row['tag'] == tag and 'character_base' in row for row in group['candidates']):
        role = 'character'
    elif tag in IDENTITY_TAGS:
        role = 'identity'
    elif tag in {'penis', 'pussy'}:
        role = 'content'
    elif tag in {'throne', 'sitting_on_throne'} and group.get('priority') != 'required':
        role = 'detail'
    elif tag in VIEWPOINT_ORDER:
        role, priority = 'composition', VIEWPOINT_ORDER[tag]
    elif role in {'pose', 'expression'}:
        actor = group.get('_actor_order', 0)
        priority = ACTION_ORDER.get(tag, 5)
    elif role == 'composition' and group.get('priority') != 'required':
        role, priority = 'pose', 6
        actor = float('inf')
    return ROLE_ORDER[role], actor, priority, group.get('_position', 0)


def trace_coverage(lookup: list[dict], decisions: list, translation: str) -> None:
    reported = {item['group']: item for item in decisions if isinstance(item, dict) and type(item.get('group')) is int}
    counted = {group['evidence']: group['selected'][0] for group in lookup
               if group['role'] == 'count' and group['evidence'] and group['selected']
               and PERSON_COUNT.fullmatch(group['selected'][0])}
    selected_by_role = {(group['role'], group['polarity'], tag) for group in lookup for tag in group['selected']}
    for group in lookup:
        group.pop('_pin', None)
        group.pop('_pin_evidence', None)
        group.pop('_position', None)
        group.pop('_actor_order', None)
        if group['selected']:
            group['coverage'] = 'selected'
            continue
        if group['role'] == 'count' and (tag := counted.get(group['evidence'])):
            group['coverage'] = 'covered'
            group['coverage_reason'] = f'同一人数要求已由 {tag} 表达。'
            continue
        if len(group['candidates']) == 1:
            tag = group['candidates'][0]['tag']
            if (group['role'], group['polarity'], tag) in selected_by_role:
                group['coverage'] = 'covered'
                group['coverage_reason'] = f'同一标签已采用 · {tag}'
                continue
        decision = reported.get(group['id'], {})
        english, reason = decision.get('english'), decision.get('reason')
        present = isinstance(english, str) and len(english.strip()) >= 8 and english.strip().casefold() in translation.casefold()
        if present:
            group['coverage'] = 'english_only'
        elif group['priority'] == 'required':
            group['coverage'] = 'unresolved'
        else:
            group['coverage'] = 'not_selected' if group['candidates'] else 'lookup_miss'
        if present:
            group['coverage_reason'] = english.strip()[:200]
        elif isinstance(reason, str) and reason.strip():
            group['coverage_reason'] = reason.strip()[:160]


def translate_with_tags(db_path: Path, source: str, notes: str, ask, style: str) -> dict:
    scene = {'中文原文': source, '本次补充说明': notes}
    canvas, ratio_evidence = request_canvas(source, notes)
    if canvas:
        scene['已确认画幅'] = canvas
    try:
        extraction = json.loads(ask(EXTRACT_PROMPT, scene))
    except ValueError:
        raise TagTranslationError('模型返回的画面拆解格式有误，请重试。') from None
    if not isinstance(extraction, dict) or not isinstance(extraction.get('groups'), list):
        raise TagTranslationError('模型返回的画面拆解格式有误，请重试。')
    lookup = lookup_groups(db_path, extraction['groups'], source, notes)
    candidate_groups = [
        {
            'id': group['id'], 'role': group['role'], 'concept': group['concept'],
            'evidence': group['evidence'], 'priority': group['priority'], 'actor': group['actor'],
            'polarity': group['polarity'], 'scope': group['scope'],
            'candidates': [{key: row[key] for key in ('tag', 'chinese', 'definition', 'usage', 'identity_exact') if key in row}
                           for row in group['candidates']],
        }
        for group in lookup if not group.get('_pin') and (group['candidates'] or group['priority'] == 'required')
    ]
    checked_tags = list(dict.fromkeys(group['_pin'] for group in lookup if group.get('_pin')))
    response, result = read_result(
        ask(translation_prompt(style) + '\n\n' + SELECT_PROMPT,
            {**scene, '已确认正向标签': checked_tags, '本地词库候选': candidate_groups}), style,
    )
    selections = response.get('selections')
    if not isinstance(selections, list):
        raise TagTranslationError('模型返回的标签格式有误，请重试。')
    rejections = response.get('rejections')
    if not isinstance(rejections, list):
        rejections = []
    result = apply_canvas(result, canvas)
    apply_sitting_pose(result, source, notes)
    tags = confirm_tags(lookup, selections, rejections, notes, source)
    decisions = response.get('decisions')
    trace_coverage(lookup, decisions if isinstance(decisions, list) else [], result['translation'])
    if canvas:
        group = next((group for group in lookup if group['role'] == 'composition' and not group['candidates']
                      and ratio_evidence in group['evidence']), None)
        if group is None:
            group = {'concept': '画幅', 'evidence': ratio_evidence, 'kind': 'attribute', 'polarity': 'positive',
                     'queries': [], 'candidates': [], 'selected': []}
            lookup.append(group)
        group.update(priority='required', coverage='format', coverage_reason='宽高比作为画幅参数。')
    diagnostics = {
        'received_groups': len(extraction['groups']),
        'extracted_groups': sum(group.get('origin') in ('extract', 'merged') for group in lookup),
        'source_groups': sum(group.get('origin') == 'source' for group in lookup),
        'hit_groups': sum(bool(group['candidates']) for group in lookup),
        'selected_groups': sum(bool(group['selected']) for group in lookup),
    }
    return {**result, 'tags': tags, 'lookup': lookup, 'tag_diagnostics': diagnostics}
