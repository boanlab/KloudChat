---
title: Working with skills and building agents
---

# Working with skills and building agents

For work such as minutes, a bullet-style briefing or comparing options, use **official skills**. Turn a skill on in a conversation to use it right away. For work you do often, combine a few skills into an agent of your own. There are no built-in agents.

## Official skills

These are skills the administrator has shared with everyone. They appear under **Official skills** in **+** → **Show more** → **Skills** in the composer. When you select one, it's added to your skills and turned on.

| Skill | Screen | What it does |
|---|---|---|
| Meeting minutes (회의록 작성) | Report | Organizes decisions, action items (task, owner, due date, source, note) and open items from a transcript, notes and follow-up emails, in the **Minutes** format. Times, deadlines, agreements, owners, recommendations and next-meeting agendas that aren't in the notes are never made up. They're left out or marked, as in 「(확인 필요)」 (needs checking), 「미정」 (TBD) or 「[장소]」 (place). The date, place and attendees in the notes are kept as given, and minutes written in English have an English header (Meeting, Date, Location, Attendees, Prepared by). Duplicate rows are kept once. If the day of the week in the notes doesn't match the calendar, the date is marked where it first appears, as in 「(화, 확인 필요: 달력상 수요일)」. |
| Bullet-style briefing (개조식 보고) | Report | Turns notes and emails into a one-page bulleted briefing (□ ○ - ㆍ) that a manager can make a decision from. Uses the **Bullet-style report** format, one page by default. |
| Comparison and decision report (비교·결정 보고) | Report | Compares 2–5 options on the criteria you ask for and recommends one. Uses the **Comparison report** format. |
| Official letters and drafts (공문·기안 초안) | Report | Drafts plans, results reports, approval documents and notices. Doesn't search the web, and adds images only when asked. |
| Slide deck (슬라이드 구성) | Slides | Creates presentation slides with one claim per slide and the conclusion first. |
| Data extraction and totals (자료 추출·집계) | Chat | Reads Excel and CSV files with code, extracts the columns you need, and creates tables and charts with totals by item. It also records the rows it removed or changed. |
| YouTube transcript and summary (YouTube 영상 전사·요약) | Chat | Gets the captions, or a transcript of the audio if there are none, through the **YouTube transcript** service and summarizes only that content. |
| Deep research (심층 조사) | Chat | Searches the web and papers several times through the **Deep research** service and organizes the findings with sources. This takes a few minutes. Include 「심층 리서치로」 (with deep research) in the request to run the detailed mode (5–15 minutes). The progress steps show whether quick or detailed research ran. |
| Translation (번역) | Chat, Report | Translates everything between Korean and English, and other languages on request. Names, numbers, units, tables, lists and code are kept as is, and terms are translated consistently. Only ambiguous parts get a 「번역 메모」 (translator's note). Ask for 「직역」 (literal) or 「의역」 (free), and 「격식체」 (formal) or 「평어체」 (plain). |
| Press release (보도자료) | Chat, Report | Writes a press release with a headline, subheadline, a who-what-when-where-why lead, a body that starts with the most important points, a description of the organization and contact details. Quotes use only statements in the source (if there's only a name, a draft quote is marked 「가안」), and figures that aren't in the source are never added. The release date, embargo and contact are left as brackets for you to fill in. You can set a length, such as 「A4 1장」 (one A4 page) or 「800자 이내」 (up to 800 characters). |
| Create chart (차트 만들기) | Chat | Creates a bar, line or stacked bar chart from the numbers in a table and shows it next to the conversation. Only values in the source or calculated with code are used. |
| Proofread and edit (교정·윤문) | Chat · Report · Slides | Fixes spelling and spacing and polishes sentences and tone while keeping the meaning and facts. Shows the original and the reason for each change. |
| Internal announcement (사내 공지·안내) | Chat · Report | Writes announcements, policy changes, maintenance notices, weekly progress reports and FAQs. If something essential such as who it applies to or when is missing, it asks first. |

## Other skills and what a skill includes

Excel files are created on the [Sheet](../write/sheet) screen, not by a skill. Other skills are Spreadsheet cleanup, PDF table → Excel, Grounding check, Ask for missing details, Calculation and unit check, Mask personal data and Date calculation. If the **Time** service is available, Date calculation gets today's date from it.

A skill includes its own document format, checks and missing-information questions. For example, if you turn on **Meeting minutes** on the report screen, the document is written in the **Minutes** format. You're asked for the meeting date and attendees before writing, and the evidence and format are checked afterwards. A skill stays on until the conversation ends, including when you approve the outline.

## Using a skill in a conversation

1. Select **Report** on the home screen.
2. In the composer, select **+** → **Show more** → **Skills** → **Meeting minutes**.
3. Paste the meeting notes or transcript and send "Turn this into formal meeting minutes".

Skills you turn on in Chat also apply when you ask for a document and the conversation switches to a report or slides. Skills that need tools and can't be used on that screen are left out, and a notification lists them.

You can use **Bullet-style briefing** ("a one-page briefing for my manager") and **Comparison and decision report** ("compare these three products on annual cost and must-haves, and choose one") the same way.

## Translation, press releases and charts

- **Translation**: Turn on the skill in a conversation, paste the text and send a request such as "into English, free translation, formal". To set terms, add them to the request, as in "Term: 학생지원팀 = Student Support Office". To translate a whole long document, turn on the skill on the report screen. The headings and order of the original are kept, and no summary or recommendation is added.
- **Press release**: Paste your material on an event, agreement or award and send "as a press release, one A4 page". If the material has no statement to quote, no quote is written and you're told so at the end of the answer. If there's only a name, such as the CEO's, a draft quote is written from the purpose and plans in the material and marked 「(가안, 본인 확인 필요)」 (draft, to be confirmed by the speaker). On the report screen, include 「보도자료」 (press release) in the request to add the release date, embargo and contact fields to the header.
- **Create chart**: Paste a table and send "monthly sales by branch as a bar chart". The chart opens next to the conversation. To add the chart to an Excel file as well, ask for "an Excel chart too" on the [Sheet](../write/sheet) screen.

## Writing an agenda before the meeting {#before-the-meeting-the-agenda}

The **Meeting agenda** (회의 안건) format goes with the minutes. On the report screen, include 「회의 안건」 or 「안건지」 (agenda) in the request and send the items and their owners. The document has the same header as the minutes (meeting, date and time, place, attendees, author), an agenda table (order, item, owner, time, goal), points to review for each item, pre-reads and the decisions needed. The goal is information, discussion or decision. If the material doesn't name an owner, it's marked 「미정」 (TBD) with a note on what to confirm. If the meeting date or attendees are missing, you're asked before writing.

## Building an agent from skills

Go to **Customize** → **Agents** → **Add** → **Create agent**, and add skills with **+ Add skill (including the store)** under **Skills and tools** › **Skills**. Skills set to **Always** apply to every conversation with the agent (up to six). The list shows your skills and those in the store. **Install and add** copies a store skill to your skills. To start from a single skill, select **Create an agent with this skill** on its detail screen. If you set a skill that works only in reports or slides to **Always**, that screen becomes the agent's opening screen. Each skill's document format, checks and missing-information questions also apply, but a document format or detailed settings set on the agent take priority. Skills set to **When needed** are used only when the model decides it needs them. With **Set manually**, only the skills in the list are used, and only these can be selected in the composer ([An agent's skills](agents#an-agents-skills)).

## A minutes agent

| Field | Value |
|---|---|
| Name | Our team's minutes |
| Instructions | 작성자는 「기획팀 [이름]」으로 적는다. 실행 항목은 담당 팀 순서로 정렬한다. (Include only what's specific to your team. The skill already covers how to write minutes) |
| Always | Meeting minutes |
| Extra work | Prepare before writing · Review after writing · Finish (Export to a file after writing: HWPX) |
| Format & design › Design brief | 본문은 명조, 제목은 고딕. 강조색은 남색 하나만. (serif body, sans-serif headings, navy as the only accent) |
| Advanced › Screens | Report |

## A briefing agent

Set **Bullet-style briefing** to Always, the design brief to 「본문은 명조」 (serif body) and the screen to **Report**. In the instructions, include only what's always the same, such as the reader (「시설과장님」, the facilities manager) and the approval line.

## A purchase review agent

Set **Comparison and decision report** to Always and the screen to **Report**. Put your organization's criteria in the instructions, such as 「판단 기준은 3년 총비용, 유지보수, 도입 일정 순서」 (three-year total cost, maintenance, then rollout schedule), so you don't have to repeat them in every request.

## A data totals agent {#a-tally-agent}

Set **Data extraction and totals** to Always. Under Skills and tools › Tools, select **File operation**, **Draw chart** and **Calculation**, and set the screen to **Chat**. Upload a spreadsheet and ask for "totals and ratios by department in a table". If the deadline, period or denominator isn't clear from the data, you're asked first.

## A regulations agent

1. Create an agent and set **Date calculation** to Always. In the instructions, include only what's always the same, such as "Find the relevant article in the regulations and cite it as [n], state which effective date the answer is based on, and if the sources don't cover it, say so and point to the department in charge".
2. Upload the regulation files under **Sources** and enter **Department and contact**.
3. Under **Extra work**, select **Pre-publication check** (Hold unsupported answers · Mask personal data).
4. Test it, then select **Share** to share it with your organization if needed. To let it answer from your sources too, turn on **Also answer from my attached files**. Otherwise people who add it need to upload their own.

## Video and research agents

- **Lecture video notes**: Set **YouTube transcript and summary** to Always and the screen to **Chat**. In the instructions, describe the format you want, such as "five key points and a glossary table". The **YouTube transcript** service must be on.
- **Trend research**: Set **Deep research** (심층 조사) and **Grounding check** to Always and the screen to **Chat**. The **Deep research** service must be on, and each run takes a few minutes.

## Creating your own version {#making-the-same-as-your-own-skill}

You can create a skill that works like the official ones. Go to **Customize** → **Advanced** → **Skills** → **Add** and write the steps. Under **Automatic checks and scripts**, set the **Checks to run**, how strict they are, **Web search** and **Image**, and **Missing-information questions**. If you upload a SKILL.md, put `checks`, `check_options`, `questions` and `process` in the YAML front matter.
