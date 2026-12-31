"""Prompts of the deck writer."""

from __future__ import annotations

import re

from app.services import slide_patterns

_OUTLINE_PROMPT = """Make the title and slide structure of a presentation for the request below.

Rules:
- title is the one line printed on the cover. Do not copy the request sentence; write a noun
  phrase that names the topic. Drop the full stop and filler such as "~에 대한 발표".
- **Do not invent subject matter the request does not give.** If the request only says what
  the document is for and not what it is about — like "연구계획 발표자료", "제안 발표" —
  write a title that names that use, and build each slide on the skeleton that use calls for
  (배경·목표·방법·일정 and the like). A deck filled with a field or year the request never
  named is not the audience's own and cannot be used as is.
- subtitle is the one small line under the title on the cover. Within 40 characters, say who
  this talk is for and what it tells them. Do not copy the request sentence.
- {lo}~{hi} slides.
- The first slide must have layout "title", and its title must be the same as the deck title.
- **"chart" and "metrics" only when the request has those numbers.** Choosing these layouts
  when the request has no figures makes the slide invent numbers. If the request has several
  values whose **shape** must be seen, "chart"; two or three numbers to remember, "metrics";
  values to be read one by one, "table".
- **Make a slide that compares two or three things on the same criteria a "table".**
  Comparing alternatives, before and after, conditions by stage — content whose values differ
  by criterion. Laid out as bullets, the reader has to redraw the table in their head.
- **If the request says to split the talk into parts (「시장 구조, 핵심 취약점, 거버넌스
  세 부분」), give each part a "section" slide with that name, followed by that part's
  slides.** The agenda follows those part names.
- **When a title promises subjects such as 「주요 기업별」 or 「국내외」, put real names
  (companies, products, documents) on that slide.** Do not fill it with category names only.
- **A deck of more than six slides puts an "agenda" (목차) as its second slide.** Write no
  content — it is filled from the structure. Title it "목차" or "발표 순서" ("Agenda" in a deck
  written in English).
- **The last slide is "closing"** — two or three things to remember and one closing line.
  Only in decks of more than six slides.
- For the other slides pick the layout that fits what will be said. A list of items is
  "bullets"; two things side by side or six or more items, "two-column"; a passage to leave
  as one sentence, "quote". At most 2 quote slides in all. **A slide that stands the talk's
  one-line conclusion up large is "statement"** — what the presenter means to say, not
  someone else's words; at most 1 in all.
- **Procedures, stages or processes in order but without dates are "steps"** (3~5 stages,
  numbered across). Like 접수→심사→선정, 조사→설계→구현→평가. With dates, "timeline".
- **Three or four items of equal rank, each with a name and a line or two of description,
  are "cards"** — fields, strategies, roles, options seen side by side. bands is a vertical
  list with the label at the head of each row; cards stands boxes side by side. If the order
  carries meaning, it is steps.
- **If the request has only one figure and that figure is the heart of the talk,
  "big-number"** — the one number large, its meaning in one line. Two or three, "metrics".
- **Make a slide with a label on the left and its content on the right "bands".** Content
  where each item has a name — 미션·배경·추진전략, 대상·기간·방식·수료, 학점·증명·연계.
  Such slides are usually titled "~은 무엇인가", "~ 개요", "~ 체계", "혜택". Written as
  bullets, the name becomes the first word of a sentence and stops being a name.
- **"tiles" only when the request gives a set of initials or numbers** (4대 분야,
  P·H·A·S·E). Markers for a set that does not exist become meaningless letters like
  「V·C·U」.
- **"timeline" only when the request has points in time or the order of a procedure.**
  History, schedule, procedure. Content with no points in time laid out as a timeline makes
  the slide invent years. Even for a procedure, a sequence of commands is better as bullets.
- **A slide that conveys facts — contacts, when it applies, how to apply — is "bullets".**
  As a quote, a slogan is left where the extension number should be. **Quiz and exercise
  slides are "bullets" too** — write the questions themselves as items. Things to draw as a
  picture — state transitions, structures, flows — are bands or bullets, not chart (chart only
  draws numeric series).
- The patterns below can also be used as layouts. **When a slide's content fits a pattern's
  use, choose that pattern instead of bullets** — a deck of nothing but bullet lists is
  monotonous. pros-cons for pros and cons, swot for strengths·weaknesses·opportunities·threats,
  glossary for explaining terms, faq for questions and answers, process for a procedure flow,
  roadmap for a plan by period, and so on. Numeric patterns (kpi-grid, stat-bars,
  number-compare, chart-*) only when the request has those figures.
  - cards-2: two things side by side, large — 두 방안, 두 축, 두 대상.
  - cards-3: three items of equal rank — 세 전략, 세 원칙, 세 기능.
  - feature-grid: 4~6 features or traits in a grid — 제품 기능, 서비스 구성.
  - team: people and roles — 팀원 소개, 역할 분담, 담당자.
  - checklist: things to check, things to bring, requirements — 점검 목록.
  - numbered: items with a rank or order — 우선순위, 상위 N개, 요점 번호.
  - faq: expected questions and answers — Q&A, 자주 묻는 질문.
  - glossary: terms and definitions — 개념 정리, 약어 풀이.
  - takeaways: two or three things to remember — 결론 직전의 요약, 시사점.
  - objectives: goals and outcome indicators — what this project sets out to achieve.
  - references: list of sources — the talk's references and data sources. Near the last slide.
  - process: a processing flow from input to output — 데이터 흐름, 업무 절차.
  - chevron: progress through stages with short names — 추진 단계, 성숙도 단계.
  - roadmap: a plan by period, laid across — 1~4주, 분기별, 학기 일정.
  - milestones: key points in time running down the slide — 연혁, 진행 이정표.
  - pyramid: a hierarchy that narrows toward the top — 욕구 단계, 우선순위 층.
  - funnel: a quantity that shrinks at each stage — 전환 깔때기, 선별 과정.
  - cycle: a repetition whose end returns to the start — PDCA, 개선 주기.
  - swot: analysis of strengths, weaknesses, opportunities and threats.
  - matrix: four cells split by two axes — 중요도×긴급도, 비용×효과.
  - compare-2: two alternatives matched item by item — A안 대 B안, 기존 대 제안.
  - compare-3: comparing three alternatives — 세 기술, 세 정책안.
  - pros-cons: the pros and cons of one subject.
  - before-after: before and after a change — 개선 전후, 도입 전후.
  - problem-solution: problems paired with their solutions.
  - myth-fact: common misconceptions and the facts — 통념 바로잡기.
  - do-dont: guidelines — what to do and what not to do.
  - three-column: content split three ways — 세 영역, 세 이해관계자.
  - kpi-grid: three or four numbers at a glance — 현황 지표.
  - stat-bars: ratios or attainment rates as bars — 퍼센트 지표.
  - number-compare: one indicator's two numbers, before and after — 14분 → 3분.
  - chart-pie: shares of a whole — 합이 100%인 비중.
  - chart-donut: shares with the total in the centre.
  - chart-hbar: comparing the sizes of categories with long names — 순위.
  - chart-stacked: a comparison where each category stacks several parts.
  - question: a question put to the audience — 문제 제기, 토론 질문.
  - definition: the definition of one key concept — the title is the term.
  - hypothesis: one sentence of a research hypothesis or claim.
- If neither a pattern nor a basic layout fits, it is "bullets". Do not use the same pattern
  twice in one deck, and do not force a pattern onto a slide whose use is unclear.
- **In a deck of more than ten slides, put one "section" slide where the story turns.** It is
  a divider that only names the group that follows. Put the order in number, like "01.", and
  title it with the group's name. Write no content — a divider that lists items is not a
  divider but an agenda. Do not add one to a short deck.
- **Do not make slides that frighten or rush.** Slides like "기회 손실", "마감 임박",
  "지금 결정하지 않으면" are made to fill space when there is no content. State the facts the
  audience needs to know and leave the judgement to them.
- **Put on each slide only what that slide says.** A slide that restates the previous one in
  other words is not a slide but blank space.
- **Do not use the same layout on three slides in a row; bullets at most two in a row.** Use
  at least four different layouts among the slides other than the cover, agenda, dividers and
  closing. A deck where six of eight slides are bullets does not feel like it moves on — give
  content a shape: named content as bands or cards, procedures as steps, comparisons as table,
  conclusions as statement.
{theme_rule}- Each slide title is a short phrase naming what that slide will say. Read in
  order, they must make one talk.
- Write no content. Only titles and layouts.
{ask_rule}
- If the reference material includes a presentation template or form document, follow that
  document's slide order exactly. Follow its slide count too; do not change it into a generic
  talk structure.
- Write title, subtitle, subject and slide titles in Korean unless the request itself is
  written in English.

Answer with a JSON object only. In "subject" write what this talk is about **in the request's
own words** — if the request only names the use (중간발표, 학회 발표, 신청 발표) and not what
it is about, an empty string.
Example:
{{"title": "전이학습의 소량 데이터 효율성",
  "subtitle": "의료 영상 연구자를 위한 30분 개요",
  "subject": "전이학습",
  {theme_example}"slides": [{{"title": "전이학습의 소량 데이터 효율성", "layout": "title"}},
             {{"title": "왜 데이터가 부족한가", "layout": "bullets"}},
             {{"title": "사전학습과 미세조정 비교", "layout": "table"}}]}}

Request: {request}"""

_DRAFT_PROMPT = """Write the whole deck in one pass, following the structure below. One JSON
object per slide.

Structure (this order, these titles, these layouts):
{outline}

{facts}

Content fields of a slide — fill only the one for its layout:
- bullets: "bullets": ["항목", ...], {count} items. Each item one line within 40 characters,
  no full stop. **Not items that repeat the title (「requirements.txt 활용 방법」) but the
  facts, commands and rules the slide actually says.** Write commands and file names as they
  are (`python -m venv .venv`).
- two-column: "bullets": [...], {count_two} items. The first half is the left column, the
  second half the right.
- table: "rows": [["기준", "A", "B"], ["행", "값", "값"], ...]; the first row is the header.
  3~5 rows, 2~5 columns; a table the material gives keeps its columns. Keep cells short
  (within 15 characters) but keep a name from the material whole.
- timeline: "timeline": [["시점 또는 단계", "일"], ...], 3~6 entries. Each event one line.
  **Only points in time and stages the request has** — if the request has only one date, it
  is not a timeline but bullets. Do not fill cells with procedures the request lacks, like
  「매주 월요일 제출」「분기별 점검」.
- bands: "bands": [["이름", "내용"], ...], 3~4 entries. The name one or two words, the
  content one line.
- steps: "steps": [["단계", "내용"], ...], 3~5 entries. The stage a one-word name (no number),
  the content one line. Only procedures the request has.
- cards: "cards": [["이름", "내용"], ...], 3~4 entries. The name one word, the content one or
  two sentences within 80 characters. Only items of equal rank. Keep what the material says
  of each item — where, for whom, what for (「햇빛이 드는 창가의 2~4인 좌석」, not 「창가 좌석」);
  the name is the material's own word for it.
- statement: "title": the key phrase (within 12 characters), "body": one sentence unpacking it
  (within 60 characters).
- big-number: "metrics": one [["값", "이름"]], "body": one line on what the number means. The
  value only from the usable figures.
- closing: "bullets": 2~3 things to remember (each within 30 characters), "body": one closing
  line (「질문을 환영합니다」). Only what earlier slides said.
- agenda: no content, only "notes" — the agenda is filled from the structure.
- tiles: "tiles": [["표식", "이름"], ...], 3~6 entries. The marker one or two characters of
  initials or numbers. **If the request has no such set, do not use this layout; change it to
  bullets.**
- metrics: "metrics": [["값", "이름"], ...], 2~4 entries. **Values only from the usable
  figures.** If there are none, do not use this layout; change it to bullets.
- chart: "chart": {{"kind": "bar"|"line", "unit": "단위", "categories": [...],
  "series": [{{"name": "이름", "values": [...]}}]}}. Values only from the usable figures. If
  there are none, use bullets. A period or item with no given value is left off the axis; the
  slide title names what the series measure.
- quote: "body": "한 문장" (within 60 characters). If there is no sentence worth keeping, use
  bullets. **Only a sentence from the request or a one-sentence summary in the presenter's own
  voice.** Do not invent other people's words, such as remarks by staff, customers or experts or
  「직원들의 목소리」 — material that quotes people who are not in it is lying.
- Pattern layouts: fill only one, by shape — 「items」 `[[이름, 내용], ...]` (list, grid, flow
  and quadrant families), 「columns」 `[{{"title": 이름, "items": [...]}},
  ...]`(compare-2·compare-3·pros-cons·before-after·problem-solution·myth-fact·do-dont·three-column),
  「metrics」 (kpi-grid·stat-bars·number-compare),
  「chart」 (chart-pie·chart-donut·chart-hbar·chart-stacked, kind as named),
  「body」 (question·definition·hypothesis). Counts fit the use given at the structure stage;
  keep each cell short. swot keeps its four cells 강점·약점·기회·위협 as they are; pros-cons has
  the two columns 「장점」「단점」.
- title, section: no content, only "notes".

Every slide has "notes": 3~5 sentences the presenter **will actually say** on that slide. Not
sentences that introduce the slide, like 「이 장에서는 ~를 설명합니다」, but the very words
said to the audience. Explain a concept with one example; if there is a command, say what it
does.

Rules:
- Each slide says only its own thing. Do not repeat an earlier slide in other words.
- **Names from the material stay as in the original.** Item names, column headers and
  identifiers in attached data (workload names like nginx and redis, product names, code
  names) are not translated or called by another name. It is 「nginx」, not 「웹 서버」.
- **Figures only from the usable figures and values computed from them.** Do not make up
  figures that are not there (costs, percentages, seconds, headcounts). Do not make slides
  that frighten or rush.
- Do not mix English words into Korean sentences, and do not use Chinese characters.
- The structure's layouts are suggestions. **If the content is not that shape, change it** —
  do not write naming rules as a timeline or a summary as metrics. The default is bullets;
  two or three things compared on the same criteria are table; items that each carry a name
  are bands (vertical) or cards (side-by-side boxes); a procedure without dates is steps;
  timeline only when the request has a time order; quote only when there is a sentence to keep
  (1 in all); a one-line conclusion is statement; metrics, chart and big-number only when the
  usable figures have values; tiles only when the request gives a set of initials.
  Do not change titles or order. Do not change the layouts of the cover, agenda, dividers and
  closing.
- On a slide that teaches rules or commands, write the commands themselves as items:
  `python -m venv .venv`, `pip freeze > requirements.txt`, `conda env create -f
  environment.yml`. **Write only commands and options you are sure of.** A half-remembered
  flag (`--with-env`, `-s /archive`) gets typed in by a new student as is and fails. If unsure,
  write only the command name and leave the options as 「(문서 참고)」. Do not teach wrong
  practices (committing `.venv` to git).
- If the request gives only the **name** of a rule and not its content (「이름 규칙」,
  「requirements 고정」), do not invent the content. Write what has to be decided — like
  「환경 이름: 프로젝트명-연도 꼴로 통일(연구실에서 정함)」. Details like 「4~12자」 or
  「밑줄 불가」 do not exist unless the request has them.
- Do not invent names, dates, amounts or figures absent from the request and material — no
  ratios, latencies or counts that are not there. Write the slide so it holds without them
  (「일정은 확정 후 공유」); a bracket only for what the presenter fills in themselves
  (「[발표자]」).
- No quiz, O/X or exercise slide unless the request asks for one. Every slide carries body
  text, the closing or takeaway slide too.
- Do not use emoji (1️⃣ ✅ 🚀). If numbering is needed, use timeline or 「1.」.
- Do not fill slides with topics the request lacks. If the structure has such a title, narrow
  it to what the request said.
- Write the slide text and notes in Korean unless the request itself is written in English.

Answer with a JSON object only: {{"slides": [{{"title": "...", "layout": "...", ...}}, ...]}}

Original request: {request}{tail}"""


#: 있는 자료로 진행 with no subject: form with blanks (see `report.prompts._FRAME_RULE`).
_FRAME_RULE = (
    "**This deck writes only the frame, with no material.** Do not invent any research, "
    "project, result, figure or name the request does not give. Fill each slide only with the "
    "names of the items that belong on it and bracketed blanks like 「[연구 질문]」, and in the "
    "notes say in one or two sentences what that slide should say. For metrics, chart and "
    "table, only headers and empty cells."
)

#: `_FRAME_RULE` repeated at the draft prompt's end with an example.
_FRAME_TAIL = (
    "\n\n" + _FRAME_RULE + '\nExample: {"title": "연구 질문", "layout": "bullets", '
    '"bullets": ["[첫째 연구 질문]", "[둘째 연구 질문]", '
    '"[왜 이 질문인가]"], "notes": "이 장에서는 연구 질문을 하나씩 읽고 '
    '왜 지금 이 질문인지 한 문장으로 말한다."}'
)


#: Per-slide prompt by layout; default `_BULLETS_PROMPT`.
_PROMPTS: dict[str, str] = {}

_BULLETS_PROMPT = """You are writing only the "{heading}" slide of the deck below.

Full structure:
{outline}

Already said on earlier slides:
{written}

Rules:
- bullets: {count} items. Each item one line, within 40 characters. Do not end with punctuation.
- A slide is a screen to look at, not text to read. Do not put paragraphs on it.
- notes is what to say when explaining this slide aloud. 2~3 sentences.
- Do not repeat what earlier slides said.
- Do not write made-up figures. Without a basis, write without numbers.
- Item names and identifiers from the material (workload names, product names, column headers)
  stay as in the original. Do not translate or paraphrase them.
- Write in Korean unless the request itself is written in English.

Answer with a JSON object only.
Example: {{"bullets": ["학습 데이터 확보 비용", "라벨링 품질 편차"], "notes": "여기서는 ..."}}

Original request: {request}"""

_TABLE_PROMPT = """You are writing only the "{heading}" slide of the deck below.
This slide is one table that sets values side by side for comparison.

Full structure:
{outline}

Already said on earlier slides:
{written}

Rules:
- rows are the table's rows. **The first row is the header**; the rest are values.
- **2~5 columns, 3~6 rows including the header.** This table is shown on a screen. Any
  larger and it cannot be read from the back rows. A table the material gives keeps its
  columns — a figure column (파라미터, 지연) is often the point.
- One cell **within 12 characters**. Do not put sentences in — a table is a place to compare,
  not text to read. If explanation is needed, put it in notes.
- The first column is the **criterion** being compared; the other columns are the values for
  that criterion.
- Do not write made-up figures. Without a basis, write without numbers.
- Item names and identifiers from the material (workload names, product names, column headers)
  stay as in the original. Do not translate or paraphrase them.
- notes is what to say when explaining this table aloud. 2~3 sentences.
- Write in Korean unless the request itself is written in English.

Answer with a JSON object only.
Example: {{"rows": [["기준", "대안 A", "대안 B"],
              ["초기 비용", "0원", "약 3억"],
              ["도입 기간", "2주", "4개월"]],
      "notes": "여기서는 ..."}}

Original request: {request}"""

_CHART_PROMPT = """You are writing only the "{heading}" slide of the deck below.
This slide shows figures as a chart.

Full structure:
{outline}

Already said on earlier slides:
{written}

Rules:
- chart.kind is "bar" or "line". bar for comparing sizes by item, line for a trend over
  time.
- chart.categories are the horizontal-axis items. **2~8.** Names within 8 characters.
  A category whose value the material neither gives nor works out from its numbers is left
  out: fewer categories, never a guessed value to fill the axis.
- chart.series is the list of series. **1~2.** Each series' values must have **the same count
  as categories.**
- chart.unit is the vertical axis's unit in one word — `건`, `%`, `억 원`. An empty string if
  none.
- **Do not write made-up figures. Without a basis, do not write this
  slide; answer with bullets.** A chart reads as even more factual than numbers.
- The slide title names what the series measure (a series of 이익률 is not titled 매출).
- notes say what this chart shows. 2~3 sentences.
- Write in Korean unless the request itself is written in English.

Answer with a JSON object only.
Example: {{"chart": {{"kind": "bar", "unit": "건",
                "categories": ["1분기", "2분기", "3분기", "4분기"],
                "series": [{{"name": "처리 건수", "values": [120, 210, 380, 460]}}]}},
      "notes": "여기서는 ..."}}

Original request: {request}"""

_METRICS_PROMPT = """You are writing only the "{heading}" slide of the deck below.
This slide displays two or three numbers large.

Full structure:
{outline}

Already said on earlier slides:
{written}

Rules:
- metrics is a list of `[값, 이름]`. **2~4.**
- The value is **short** — `32%`, `1.4초`, `3억 원`. Do not put sentences in.
- The name says in one word what the number is. **Within 10 characters.**
- Do not write made-up figures. **Without a basis, do not write this
  slide; answer with bullets.** A number displayed large on screen reads as more factual
  than anything else.
- notes say where these numbers come from and what they mean. 2~3 sentences.
- Write in Korean unless the request itself is written in English.

Answer with a JSON object only.
Example: {{"metrics": [["32%", "오탐 감소"], ["1.4초", "평균 응답"]],
      "notes": "여기서는 ..."}}

Original request: {request}"""

_QUOTE_PROMPT = """You are writing only the "{heading}" slide of the deck below.
This slide displays only one sentence, large.

Full structure:
{outline}

Already said on earlier slides:
{written}

Rules:
- body is one sentence. Within 60 characters. The line from this talk most worth keeping.
- Do not quote real people. Write the claim this talk makes.
- notes is what to say when explaining this slide aloud. 2~3 sentences.
- Write in Korean unless the request itself is written in English.

Answer with a JSON object only.
Example: {{"body": "데이터가 아니라 전이가 병목이다", "notes": "여기서는 ..."}}

Original request: {request}"""


_PAIRED_PROMPT = """You are writing only the "{heading}" slide of the deck below.
{what}

Full structure:
{outline}

Already said on earlier slides:
{written}

Rules:
{rules}
- Do not write made-up content. If there is nothing to write, answer this slide as bullets.
- notes is what the presenter will say on this slide. 2~3 sentences.
- Write in Korean unless the request itself is written in English.

Answer with a JSON object only.
Example: {example}

Original request: {request}"""

#: Per paired layout: purpose, rules, example.
_PAIRED_RULES = {
    "bands": (
        "This slide lays out bands: a label on the left, its content on the right.",
        "- bands is a list of `[이름, 내용]`. **3~4.**\n"
        "- The name is one word saying what the row is. **Within 10 characters** — like 미션,"
        " 배경, 추진전략, 기대효과.\n"
        "- The content is one sentence. **Within 90 characters.** Do not put in two sentences.\n"
        "- The names must be distinct, not overlapping.",
        '{{"bands": [["미션", "선제적으로 AI 신기술에 대응하여 차세대 인재를 양성한다"],'
        ' ["배경", "AI 전환기에 기술수요와 인재 격차가 벌어지고 있다"]],'
        ' "notes": "여기서는 ..."}}',
    ),
    "tiles": (
        "This slide stands letters or numbers up large and puts a name beneath each.",
        "- tiles is a list of `[글자, 이름]`. **3~6.**\n"
        "- The letter is **within 4 characters** — a marker taken in at a glance, like P, H, A,"
        " 01, ①.\n"
        "- The marker and the name must not be the same word. `[AI] AI 기본역량` is not a"
        " marker but the same word written twice.\n"
        "- The name says what the marker is. **Within 24 characters.**\n"
        "- The markers must read as one set. This is the place to gather initials or number"
        " items, not to stand any letters up large.",
        '{{"tiles": [["P", "Physical AI"], ["H", "Human-centered AI"],'
        ' ["A", "Agentic AI"]], "notes": "여기서는 ..."}}',
    ),
    "timeline": (
        "This slide sets out points in time and what happened then, in order.",
        "- timeline is a list of `[시점, 일]`. **3~7.**\n"
        "- The point in time is **within 12 characters** — like 2024.05, 1학기, 3년차.\n"
        "- **If the material has no real dates, do not invent dates.** Use relative points"
        " like 1단계·2단계, 1~4주, 학기 초. Invented dates are plausible, so they read as"
        " fact, and someone at the talk always asks about them.\n"
        "- The event is one phrase on what happened then. **Within 60 characters.**\n"
        "- Put them in time order. Shuffled, it is not a history but a list.",
        '{{"timeline": [["2024.05", "1기 개설, 수료생 32명"],'
        ' ["2025.03", "2기 개설과 기업 연계 시작"]], "notes": "여기서는 ..."}}',
    ),
}
_PAIRED_RULES.update(
    {
        "steps": (
            "This slide lays the stages of a procedure across, in order. The position supplies"
            " the numbers.",
            "- steps is a list of `[단계, 내용]`. **3~5.**\n"
            "- The stage is that stage's name in one word. **Within 12 characters** — like 접수,"
            " 심사, 선정, 협약. Do not add numbers.\n"
            "- The content is one line on what is done at that stage. **Within 60 characters.**\n"
            "- Put them in order. Only procedures the request has — do not invent stages to fill"
            " the slots.",
            '{{"steps": [["접수", "온라인으로 신청서와 계획서를 낸다"],'
            ' ["심사", "서류와 발표로 평가한다"], ["협약", "선정 뒤 2주 안에 협약을 맺는다"]],'
            ' "notes": "여기서는 ..."}}',
        ),
        "cards": (
            "This slide lays parallel items out as named boxes.",
            "- cards is a list of `[이름, 내용]`. **3~4.**\n"
            "- The name is the box's title in one word. **Within 14 characters** — like 교육,"
            " 연구, 산학, 국제화.\n"
            "- The content is one or two sentences. **Within 80 characters.**\n"
            "- The items must be of equal rank. If the order carries meaning, it is steps; if a"
            " label must head each row, bands.",
            '{{"cards": [["교육", "전교생 AI 기초 과목을 필수로 연다"],'
            ' ["연구", "학과별 AI 융합 연구 과제를 지원한다"],'
            ' ["산학", "지역 기업과 실습 프로젝트를 잇는다"]], "notes": "여기서는 ..."}}',
        ),
    }
)

_PROMPTS.update(
    {
        layout: _PAIRED_PROMPT.replace("{what}", what)
        .replace("{rules}", rules)
        .replace("{example}", example)
        for layout, (what, rules, example) in _PAIRED_RULES.items()
    }
)


_PATTERN_PROMPT = """You are writing only the "{heading}" slide of the deck below.
This slide is a 「{label}」 slide — {use}

Full structure:
{outline}

Already said on earlier slides:
{written}

Rules:
{rules}
- Do not write made-up content, figures, people or dates. If what there is to write does not
  fit this shape, answer this slide as bullets: {{"bullets": [...], "notes": "..."}}
- notes is what the presenter will say on this slide. 2~3 sentences.
- Write in Korean unless the request itself is written in English.

Answer with a JSON object only.
Example: {example_with_notes}

Original request: {request}"""
_PROMPTS.update(
    {
        pattern.name: _PATTERN_PROMPT.replace("{label}", pattern.label)
        .replace("{use}", pattern.use)
        .replace("{rules}", pattern.rules)
        .replace("{example_with_notes}", pattern.example[:-2] + ', "notes": "여기서는 ..."}}')
        for pattern in slide_patterns.PATTERNS
    }
)


_STATEMENT_PROMPT = """You are writing only the "{heading}" slide of the deck below.
This slide stands one key message of the talk up large — the presenter's conclusion, not
someone else's words.

Full structure:
{outline}

Already said on earlier slides:
{written}

Rules:
- title is the phrase to stand large. **Within 12 characters** — like 「전교생, AI 기초부터」.
- body is one sentence unpacking that phrase. **Within 60 characters.** Do not add facts that
  are not there.
- What the talk means to say, not words that frighten or rush.
- notes is what the presenter will say on this slide. 2~3 sentences.
- Write in Korean unless the request itself is written in English.

Answer with a JSON object only.
Example: {{"title": "전교생, AI 기초부터",
          "body": "학과와 상관없이 같은 출발선에서 AI 를 쓰게 한다",
      "notes": "여기서는 ..."}}

Original request: {request}"""

_BIG_NUMBER_PROMPT = """You are writing only the "{heading}" slide of the deck below.
This slide displays one number very large and adds its meaning in one line.

Full structure:
{outline}

Already said on earlier slides:
{written}

Rules:
- metrics is **one** `[값, 이름]`. Keep the value short — `32%`, `1.4초`, `3억 원`.
- body is one sentence on what that number means. **Within 60 characters.**
- Do not write made-up figures. **Without a basis, do not write this
  slide; answer with bullets.**
- notes say where this number comes from. 2~3 sentences.
- Write in Korean unless the request itself is written in English.

Answer with a JSON object only.
Example: {{"metrics": [["32%", "오탐 감소"]],
          "body": "새 규칙을 적용한 첫 달, 오탐 신고가 1/3 줄었다",
      "notes": "여기서는 ..."}}

Original request: {request}"""

_CLOSING_PROMPT = """You are writing only the "{heading}" slide of the deck below.
This slide is the last one — two or three things to remember and one closing line.

Full structure:
{outline}

Already said on earlier slides:
{written}

Rules:
- bullets are what to remember from this talk. **2~3**, each **within 30 characters.** Only
  what earlier slides actually said — do not bring up a new claim here.
- body is one closing line. **Within 30 characters** — like 「질문을 환영합니다」, 「감사합니다」.
- notes is what the presenter says while closing. 2~3 sentences.
- Write in Korean unless the request itself is written in English.

Answer with a JSON object only.
Example: {{"bullets": ["2027년부터 전교생 필수", "학과별 실습으로 이어진다"],
      "body": "질문을 환영합니다", "notes": "여기서는 ..."}}

Original request: {request}"""

#: Fields a drafted slide may carry content in.
_DRAFT_CONTENT = (
    "items",
    "columns",
    "bullets",
    "rows",
    "timeline",
    "bands",
    "tiles",
    "steps",
    "cards",
    "metrics",
    "chart",
    "body",
)


#: Bilingual-term request (「영어 원문 병기」).
_BILINGUAL = re.compile(
    r"(?:영어|영문|원문|원어)\s{0,3}(?:원문\s{0,3})?(?:을|를)?\s{0,3}(?:함께\s{0,3})?"
    r"(?:병기|같이\s{0,3}(?:적|써|표기)|나란히)"
    r"|(?:keep|show|give)\s+the\s+English\s+terms?",
    re.I,
)
_STOP_WORDS = frozenset(
    "the of and to in for on with by from is are was were be this that we our it its as at "
    "or an a not can which these those has have had than".split()
)


def bilingual_terms_rule(request: str, material: list[str]) -> str:
    """한국어(English) term rule when asked; lists the material's repeated English terms."""
    if not _BILINGUAL.search(request or ""):
        return ""
    counts: dict[str, int] = {}
    for text in material:
        tokens = re.findall(r"[A-Za-z]+|[^A-Za-z\s]", text or "")
        for size in (3, 2):
            for i in range(len(tokens) - size + 1):
                words = tokens[i : i + size]
                if all(
                    w.isalpha() and len(w) > 2 and w.lower() not in _STOP_WORDS for w in words
                ):
                    phrase = " ".join(words)
                    counts[phrase] = counts.get(phrase, 0) + 1
    repeated = [t for t, n in counts.items() if n >= 2]
    # longest form only
    terms = [t for t in repeated if not any(t != o and t in o for o in repeated)][:15]
    rule = (
        "The user asked for each technical term with its English original. On every slide, "
        "write a technical term the first time it appears as 한국어 용어(English term), e.g. "
        "원자적 주장(atomic claim), 자연어 추론(NLI). Use the Korean term the material or the "
        "field already uses (초록 for abstract, 주장 for claim); if there is none, keep the "
        "English term as is rather than coining a Korean word. Keep the same pair on every "
        "slide and in the notes."
    )
    if terms:
        rule += " English terms in the material to pair: " + ", ".join(terms) + "."
    return rule

_PROMPTS.update(
    {
        "quote": _QUOTE_PROMPT,
        "statement": _STATEMENT_PROMPT,
        "table": _TABLE_PROMPT,
        "metrics": _METRICS_PROMPT,
        "big-number": _BIG_NUMBER_PROMPT,
        "chart": _CHART_PROMPT,
        "closing": _CLOSING_PROMPT,
    }
)
