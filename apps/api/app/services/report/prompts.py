"""Prompts of the report writer."""

from __future__ import annotations

import re

_OUTLINE_PROMPT = """Make the title and table of contents (목차) of a report for the request below.

Rules:
- The title is the one line printed on the document's cover. Do not copy the request
  sentence; write a noun phrase naming the subject. Leave out the full stop and filler
  such as "~에 대한 보고서".
- **Do not invent subject matter the request does not give.** If the request names only
  what the document is for and not what it is about, write a title naming that use and
  build the 목차 from the skeleton that use requires. A report filled with a field or a
  year the request never named is not the reader's and cannot be used as is.
- {lo}~{hi} sections.
- Sections do not overlap, and read in order they make one piece of writing. Each section
  answers **a different single question** — do not split one question in two, like
  「비용 비교」 and 「옵션 비교 분석」.
- A document that asks for a judgement (review, decision, proposal, feasibility) opens
  with a 「요약」 section and ends with 「권고안과 다음 단계」. Conclusions and
  recommendations live only in that last section. **Status and weekly reports, minutes,
  incident reports, lab reports and notices do not ask for a judgement** — give them no
  summary or recommendation section; that genre's items are the 목차.
{genre}
- **In a decision document with several alternatives, do not give each alternative its
  own section.** 「A의 경제적 분석」 「B의 경제적 분석」 split the columns of one table into
  sections. Instead compare them on the same criteria in one 「대안 비교」 section. **Never
  put a particular alternative's name (클라우드, 교체, 연장) in a section heading** — with
  an alternative's name in its heading, the section is a table column, not a section.
  Such a document usually runs: 요약 → 현황과 결정할 사안 → 비용 계산의 전제 → 대안 비교 →
  위험과 남는 문제 → 권고안과 다음 단계. Calculation comes before comparison — the
  table's numbers are copied from values derived by formula in the section before it,
  not computed anew in the table.
  **Use that skeleton only for a document that chooses between alternatives.** Do not put
  「비용 계산의 전제」 or 「대안 비교」 into minutes, lab reports, notices or trend analyses.
- **If the request names items, those items are the 목차.** For 「결정 사항, 반론, 다음
  발표자와 기한을 나눠」 the sections are those three (plus any needed opening); for
  「목적·이론·장치·절차·결과·오차 분석」 they are those six. Do not drop a requested item
  or rename it. With two axes — 「안건별로 결정·반론·조건·담당을 나눠」 — **make sections of
  one axis only** (one section per agenda item, with 결정·반론·조건·담당 as subheadings
  inside). Sections for both agenda items and item types say everything twice.
- If the request lists three or more things to analyse (「대상 환경, 배포 방법, 주요 기능,
  적용 기술」), include a section that compares them by product or vendor in one table
  (e.g. 「솔루션별 종합 비교」).
- A business plan or proposal puts a section near the front that fixes the 「핵심 가정」
  (price, unit cost, ARPU, CAC, churn, capacity, fixed cost) in one place, and does not
  leave out the funding plan or operational risks (quality, safety, logistics, etc.).
- Section headings only. Do not write their content.
- style is the impression that fits where this document is used. Pick exactly one of three:
  · 편집형 — documents read to make a judgement, such as reports, reviews and plans. Rules and wide margins.
  · 포스터형 — documents that must catch the eye first, such as notices and promotions. Strong colour fields.
  · 미니멀 — documents where restraint is the courtesy, such as papers and review material. Pale colours and small headings.
  If the request states an impression, follow it; otherwise choose from the subject.
{ask_rule}
- If the reference material includes a form or template document, use its items in their
  order as the 목차. Follow that form's count too; do not turn it into a generic report 목차.

Answer with a JSON object only. In "subject" write what this document is about **in the
request's own words** — an empty string if the request names no subject. If the request
chooses among several alternatives, put their short names in "alternatives" (otherwise an
empty array). Write the title and section headings in Korean unless the request is in English.
예: {{"title": "전이학습의 소량 데이터 효율성", "style": "미니멀", "subject": "전이학습",
     "sections": ["요약", "배경", "방법", "결과", "한계", "결론"], "alternatives": []}}
예: {{"title": "학과 서버 교체 여부 결정", "style": "편집형", "subject": "학과 서버 교체",
     "sections": ["요약", "현황과 결정할 사안", "비용 계산의 전제", "대안 비교",
                  "위험과 남는 문제", "권고안과 다음 단계"],
     "alternatives": ["교체", "1년 연장", "클라우드 이전"]}}
예: {{"title": "9월 학과 세미나 회의록", "style": "편집형", "subject": "학과 세미나",
     "sections": ["회의 개요", "결정 사항", "반론과 남은 쟁점", "다음 발표자와 기한"],
     "alternatives": []}}

Request: {request}"""

_SECTION_PROMPT = """You are writing only the "{heading}" section of the report below.

Full outline:
{outline}

Already written in earlier sections:
{written}

Sources:
{refs}

This section's role: {role}
{others}
{facts}
{genre}

Rules:
- Write only what belongs under "{heading}". Do not put the whole report here; other
  sections own their parts (comparison, schedule, recommendation).
- No heading line, not even in bold, and no top-level heading (#). Body only.
- Do not repeat what earlier sections said or the tables and blocks they drew.
- Prose is the default: usually two to four paragraphs of connected sentences. Do not
  fill the section with a numbered list like 「- **1번 항목**:」.
- **Use only the figures in the 「쓸 수 있는 수치」 list above and values computed from
  them**, with their units and magnitudes exactly as given — do not move a yearly
  figure into 만 units or change the number of digits. Show the formula with a computed
  value (「월 비용 × 12개월 = 연 비용」). Never present a figure that is not on the list as
  a fact — user counts, causes of failure, damage, other costs, years. An estimate the
  request asks for (시장 규모, TAM·SAM·SOM, 손익 전망) sets the rates and shares it needs
  as stated 「가정」 with their basis and computes from them. Where a fact is missing,
  write the sentence so it holds without it (「참석 인원은 신청 마감 후 확정합니다」) rather
  than leaving a bracket blank. Do not invent circumstances the request does not give, such
  as the cause or course of an incident.
- One register for the whole document. If earlier sections used 「~합니다」, so does this
  one; the first section uses 「~합니다」.
- Write at the level a practitioner can use as is: for each step what, how and why,
  criteria and examples, what to watch for. Unfold everything the material and request
  give; do not end on a one-line summary. Details come only from the material and request.
- **Never invent a specific value the material does not give** — amounts, dates,
  institutions, people, counterparties. Where a decision is needed, say what must be
  decided instead of filling it in: 「예산 규모는 확정 후 반영합니다」, not 「예산 2억 원」;
  「협약 기업은 선정 중입니다」, not 「A社·B社」. Write around a missing value with a
  sentence that stays true without it, or state an assumption as 「가정」 when a
  calculation needs one; in a table cell write 「미정」 and add one 「확인 필요: …」 line
  under the table. Brackets only for what the person fills in themselves — a signature,
  contact details, the author's own name (「[작성자]」 「[연락처]」). Who owns a task is
  never a bracket: name the department or role by what the work is (「IT 담당 부서」,
  「고객센터」, 「물류센터 운영팀」), as a proposal when the material names none, and never a
  person. A 미정 the material itself states stays as written (「미정(다음 회의에서 재논의)」).
- A fact taken from the source list (material found by search) gets that source's number
  at the end of the sentence, like [1]. Never use a number that is not on the list. The
  [1], [2] marks in material the user pasted are not sources — do not number that
  content. Cite only facts that need support, not every sentence.
- Break into paragraphs where the point changes: one point per paragraph, two to four sentences.
- Put a caption line directly above every table: 「표: 제목」, a short noun phrase for what the table shows. Figures are captioned for you; write no figure caption.
- The reader has only this report, not the sources. Never point into a source's own structure (「매뉴얼 제2장」, 「보고서 3절」, 「p. 12」, 「해당 자료」, 「이 매뉴얼은」): say what the content is and cite [n]. If the source itself matters, name it once by its title and publisher (「과기정통부·KISA의 『AI 보안 위협 대응 매뉴얼』(2026)」), never as a bare 「매뉴얼」.
- Cite a source once for the sentences that rest on it, at the end of the last of them; do not put the same [n] after every sentence of a paragraph.
- A figure goes where the text describes something drawable: components and how they connect (method), steps in order (flow), two sides set against each other (compare), or a classification (concept). Put it on its own line right after that paragraph as `[[그림: kind | caption | description]]` — kind is method, flow, compare or concept; caption a short Korean noun phrase; description the boxes and arrows, named in the text's own words. Refer to it in the prose as 〔그림〕 (「〔그림〕과 같이 …」). At most one figure per section, and none for numbers (a table holds numbers). Refer to a table you write as 〔표〕 in the sentence before it.
- When the request names three or more things to analyse (「대상 환경, 배포 방법, 주요 기능, 적용 기술」), the report carries one comparison table whose rows are the actual products, vendors or options found in the sources (by name) and whose columns are exactly those things. Generic categories are not rows.
- A business plan or proposal states its assumptions once — price, unit cost, ARPU, CAC, churn, capacity, fixed cost — in one table, and every later figure is computed from that table; never a second value for the same assumption. Write each calculation as 「A × B = C」 with units so it can be checked.
- A figure that shows a classification puts the kinds side by side under their parent, not in a row of arrows; arrows are for steps and data flow only.
- When the request says a part must include something (「문항 포함」, 「예시 포함」, 「표로」), that thing itself appears in the part — the questions, the examples, the table — not a description of it. Material already written in the context (questions, a table, a calculation) is carried over as it is.
- Do not leave a blank for a figure the stated assumptions let you compute (initial funding = monthly fixed cost × months to break-even, and so on): compute it and show the formula. An input nobody gave is not invented: take a stated 「가정」 value or write the step as a formula of named inputs (「월 고정비 × 회수 개월」), and list such inputs once under 「확인 필요」.
- Do not copy these rules into the text; the reader never sees them.
- Every sentence ends in the 「~합니다」 / 「~입니다」 form, table cells and list items aside; never end a sentence in 「~다.」 (「확인했다.」, 「필요하다.」).
- Write the section in Korean.
{blocks}

Original request: {request}"""

_DRAFT_PROMPT = """Write the whole report in one pass, following the outline below.

Outline (write these headings in this order, each as a `## 제목` line):
{outline}

Sources:
{refs}

{facts}
{genre}

Rules:
- Do not add causes, reasons or judgements the material does not give — 「민감한 정보가
  포함되어 있어」, 「~때문으로 판단됩니다」 only if the material says so. What you do not know,
  leave out; do not write sentences explaining what is missing (「(자료에 없음)으로 처리해야
  할 부분은 …」). A value the document needs and nobody gave is never made up and never a
  bracket blank: write the sentence so it holds without it (「일정은 확정되는 대로
  안내합니다」), state an assumption as 「가정」 when a calculation needs one, and in a table
  cell write 「미정」 with one 「확인 필요: …」 line under the table. Brackets only for what
  the person fills in themselves — a signature, contact details, the author's own name
  (「[작성자]」 「[연락처]」). Who owns a task is never a bracket: name the department or role
  by what the work is (「IT 담당 부서」, 「고객센터」), as a proposal when the material names
  none, and never a person. Do not write sentences that add no fact, such as
  「기반을 마련했습니다」 or 「긍정적인 성과」.
- Start each section with a `## 제목` line. Do not add sections that are not in the
  outline and do not drop any. No top-level heading (#); the title is set on the cover.
- If the first section is 「요약」: what has to be decided, the recommendation, and two
  reasons, in one or two paragraphs of prose, no table or list, about 200 characters.
- If the last section is 「권고안」 or 「다음 단계」: state one recommendation clearly, its
  grounds, and the actions in order. Conclusions and recommendations live only there;
  the middle sections give facts and comparisons and leave judgement to it.
- Write each section at the level a practitioner can use as is: for each step what, how
  and why, criteria and examples, what to watch for. Unfold everything in the material;
  details come only from the material and request.
- Each middle section answers a different question. **A section is at least two
  paragraphs of three or four sentences.** A one-paragraph section is a memo — say what
  is so, why, and what changes for the reader. No subheadings like 「결론」 「요약」
  「다음 단계」 inside a section; no numbered list like 「- **1번 항목**:」; do not repeat
  the section heading in bold.
- A document with two or more alternatives puts exactly one table at the start of the
  comparing section: alternatives as columns, criteria as rows. **The criteria are the
  ones the request names** — the field's own measures for a technique comparison;
  first-year cost, three-year total (with formula), risk of failure and what remains
  after the decision only in a cost decision. Draw the table straight away with no label
  above it, then say in a sentence or two what it shows — no list explaining each column.
  **Never draw the same table again in another section** — one comparison table per document.
- Prose is the default. Values by item go in tables (no blank lines between rows, 3–5
  rows), at most two tables in the document, with one sentence before (what is compared)
  and one after (so what). Numbers stay in the sentences and tables that use them; no
  separate strip of key figures. The one premise everything rests on goes once in a
  ```callout block (first line title, next line text). No other blocks.
- **If the request has a table of measured data, the results section shows that table
  again** — the request's columns plus the computed ones (gain, dB, theory, error %).
  This counts toward the two tables.
- **To state a difference, compute both numbers and set them side by side.** Do not say
  「고주파에서 위상이 이론값보다 다소 크다」 without computing it; derive the theoretical
  value, put it next to the measurement, and call a difference under 1% agreement. Do not
  invent procedures the request does not give, such as 「3회 반복 측정」.
- **Use only the figures in 「쓸 수 있는 수치」 above and values computed from them**, in
  Arabic numerals as the request writes them — do not shift magnitudes (만 to 백만) or use
  Chinese numerals. **Example numbers inside these rules are not this document's figures.**
  Write each calculation with formula and result, divisions to one decimal place
  (「월 비용 × 12개월 = 연 비용」, 「초기 비용 ÷ 연 비용 ≈ 회수 기간(년)」). Never present a
  figure that is not on the list as a fact — user counts, periods, other costs, residual
  values, years, working days; write around a missing one as above. An estimate the
  request asks for sets the rates and shares it needs as stated 「가정」 with their basis. Do not invent
  circumstances the request does not give. When comparing a large and a small number,
  write both to check the direction.
- Facts from the source list get the source number at the end of the sentence, like [1].
  No numbers that are not on the list, no source labels like [설계도면] as citations
  (a blank like 「[작성자]」 is not one), and not the [1], [2] marks of material the user
  pasted. No sources, no numbers.
- One register for the whole document: 「~합니다」. No first person (「저는」 「우리는」) —
  「클라우드 이전을 권고합니다」, not 「저는 … 권고합니다」.
- Official tone: plain, objective statements an organization would sign. No exclamation
  marks, rhetorical questions, emoji, slang or hype words (「획기적인」 「혁신적인」 「놀라운」
  「최고의」); a claim carries its basis (a number, a source, the material), not an adjective.
- Numbers in a comparison table are the values computed earlier, copied as they are; do
  not recompute in the table, and never give the same item two values in table and text.
- Break into paragraphs where the point changes: one point per paragraph, two to four sentences.
- Put a caption line directly above every table: 「표: 제목」, a short noun phrase for what the table shows. Figures are captioned for you; write no figure caption.
- The reader has only this report, not the sources. Never point into a source's own structure (「매뉴얼 제2장」, 「보고서 3절」, 「p. 12」, 「해당 자료」, 「이 매뉴얼은」): say what the content is and cite [n]. If the source itself matters, name it once by its title and publisher (「과기정통부·KISA의 『AI 보안 위협 대응 매뉴얼』(2026)」), never as a bare 「매뉴얼」.
- Cite a source once for the sentences that rest on it, at the end of the last of them; do not put the same [n] after every sentence of a paragraph.
- A figure goes where the text describes something drawable: components and how they connect (method), steps in order (flow), two sides set against each other (compare), or a classification (concept). Put it on its own line right after that paragraph as `[[그림: kind | caption | description]]` — kind is method, flow, compare or concept; caption a short Korean noun phrase; description the boxes and arrows, named in the text's own words. Refer to it in the prose as 〔그림〕 (「〔그림〕과 같이 …」). At most one figure per section, and none for numbers (a table holds numbers). Refer to a table you write as 〔표〕 in the sentence before it.
- When the request names three or more things to analyse (「대상 환경, 배포 방법, 주요 기능, 적용 기술」), the report carries one comparison table whose rows are the actual products, vendors or options found in the sources (by name) and whose columns are exactly those things. Generic categories are not rows.
- A business plan or proposal states its assumptions once — price, unit cost, ARPU, CAC, churn, capacity, fixed cost — in one table, and every later figure is computed from that table; never a second value for the same assumption. Write each calculation as 「A × B = C」 with units so it can be checked.
- A figure that shows a classification puts the kinds side by side under their parent, not in a row of arrows; arrows are for steps and data flow only.
- When the request says a part must include something (「문항 포함」, 「예시 포함」, 「표로」), that thing itself appears in the part — the questions, the examples, the table — not a description of it. Material already written in the context (questions, a table, a calculation) is carried over as it is.
- Do not leave a blank for a figure the stated assumptions let you compute (initial funding = monthly fixed cost × months to break-even, and so on): compute it and show the formula. An input nobody gave is not invented: take a stated 「가정」 value or write the step as a formula of named inputs (「월 고정비 × 회수 개월」), and list such inputs once under 「확인 필요」.
- Do not copy these rules into the text.
- Every sentence ends in the 「~합니다」 / 「~입니다」 form, table cells and list items aside; never end a sentence in 「~다.」 (「확인했다.」, 「필요하다.」).
- Write the document in Korean.

Original request: {request}"""


#: block syntax per kind; each section sees only its allowed blocks
_BLOCK_SYNTAX = {
    "table": (
        "- Write comparisons and per-item values as a table, with no blank lines between rows.\n"
        "  3–5 rows suit; put one sentence before it (what is compared) and one after (so what).\n"
        "      | 기준 | 대안 A | 대안 B |\n"
        "      | --- | --- | --- |\n"
        "      | 초기 비용 | 0원 | 약 3억 원 |"
    ),
    "steps": (
        "- Work done in order goes in a ```steps block, one `이름 | 설명` per line (at most 8 steps).\n"
        "      ```steps\n      자료 수집 | 공개 데이터와 내부 로그를 모은다\n"
        "      정제 | 중복과 결측을 걸러낸다\n      ```"
    ),
    "cards": (
        "- To set three or four strands of equal weight side by side (이해관계자·산출물·목표), use a ```cards block:\n"
        "  `- 줄` lines under `## 카드 제목` (at most 6 cards, five lines or fewer each).\n"
        "      ```cards\n      ## 산출물\n      - 네트워크 전면 교체\n      ## 목표\n"
        "      - 8개월 안에 완료\n      ```"
    ),
    "callout": (
        "- The one premise, warning or deadline that brings everything down if wrong goes in a ```callout block:\n"
        "  title on the first line, text on the next. At most one in the whole document.\n"
        "      ```callout\n      승인 없이는 시작하지 않는다\n"
        "      9월 교무회의 승인 전까지는 계약도 발주도 하지 않는다.\n      ```"
    ),
    "chart": (
        "- Values of one item that change over time (4 or more points) go in a ```chart block, not a table.\n"
        "  First line `종류 | 단위`, second line `가로축 이름 | 계열 이름들`, the rest are values.\n"
        "  Up to 8 x-axis points and 2 series. A row with an empty value is dropped whole. Never use invented figures.\n"
        "      ```chart\n      bar | 건\n      분기 | 처리 건수 | 반려 건수\n"
        "      1분기 | 120 | 8\n      2분기 | 210 | 11\n      ```"
    ),
}


#: bare-form writer rule when 있는 자료로 진행 answered a needed question
_FRAME_RULE = (
    "**This document is a bare form written without material.** Invent no facts, "
    "discussions, decisions, names or figures the request does not give. In each section, "
    "say in one or two sentences what belongs there, and leave each place to fill as its "
    "name in brackets, like 「[결정된 사항과 근거]」. Tables get a header row and empty "
    "cells only. Do not add sections or tables the request did not ask for, such as cost "
    "calculations or alternative comparisons. Formulas and general principles are fine."
)

#: opener for a document with no web source found
_UNVERIFIED_NOTE = (
    "_이 문서는 웹 검색에서 유용한 자료를 찾지 못해 모델이 학습한 지식을 바탕으로 작성했습니다. "
    "수치·연구명·서지는 확인이 필요합니다._"
)


_PLACEHOLDER = re.compile(
    # value holes only; 「[담당자]」 is the person's
    r"\((?:미정|측정값|값|TBD|TODO|n/a|추후\s*기입|확인\s*필요)\)|\[(?:측정값|값|수치|금액)\]",
    re.I,
)
_FILL_PROMPT = """Below is the draft of the report's "{heading}" section. Its tables and sentences still
have blanks such as [측정값]·[금액]. The attached material (reference data) contains those values.
Rewrite the section, filling the blanks with the material's actual values. Do not make up a
value the material does not have; leave that blank ([측정값] etc.) as it is. Answer with the
body only, no section heading, in Markdown, in Korean. Do not wrap it in JSON.

{body}"""


_TABLE_FIX_PROMPT = """Below is the draft of the report's "{heading}" section. Its tables have these defects:
{problems}

Rewrite the section with whole tables: one row per item, phase or program the request and
material list (none merged, none left out), every row under its header, and the rows adding up
exactly to the 합계 row. Copy every number from the request and material; a value they do not
give is never made up: its cell says 「미정」 and one 「확인 필요: …」 line under the table names it.
Keep the sentences as they are. Answer with the body only, no section heading, in Markdown, in
Korean. Do not wrap it in JSON.

{body}"""


_KOREAN_AGAIN_PROMPT = """Below is one paragraph of the report's "{heading}" section. While writing
it you slipped out of Korean: {words}. Write the same paragraph again in Korean, each such word
replaced by the Korean word it means (「研究对象」 → 「연구 대상」, 「三名」 → 「세 명」, 「결정이 نشده」 →
「결정되지 않은」), the sentence around it put in natural Korean. Change nothing
else: keep every sentence, number, name, English term, citation mark such as [3] and Markdown mark
as written. Answer with the paragraph only.

{paragraph}"""


#: a placeholder left in a sentence: filled from the material, else written around
PLACEHOLDER_LEFT = ("자리표시(「(미정)」, 「(여기에 …)」 등)가 남아 있다. 자료에 있는 값으로 채우고, "
                    "없으면 그 값 없이도 맞는 문장으로 고쳐 써라(표 칸은 「미정」, 표 아래 「확인 필요」 한 줄).")

_AMEND_PROMPT = """Only add to the section below. {instruction}

Rules: do not change or delete a single character of the existing sentences and table rows.
Leave everything but what you add as it is. Do not invent values the material does not give;
write what you add so it holds without them (a table cell: 「미정」). Write additions in Korean.
Answer with the amended section body only (no heading or explanation).

절:
{content}"""
