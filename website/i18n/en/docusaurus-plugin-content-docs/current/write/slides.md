---
title: Writing slides
---

# Writing slides

On the home screen, select **Slides** and enter the topic and audience of your presentation. The process is the same as for a report: questions, **confirming the structure**, the **Add images?** card, and then writing slide by slide.

Slides are created as a PowerPoint file. After the structure is set and each slide is written, the file opens in the [PowerPoint editor](pptx) next to the conversation, where you can also make later changes. **Start with a blank document** on the **Format** chip above the composer opens an empty file first. If you attach a PowerPoint form (`.pptx`, `.potx`), or the project or agent has **Default form files**, the slides are created on that form ([Using a form](pptx#writing-on-a-form)). A project's form appears as a **Project form** chip next to the format chip. Select ✕ to leave it out of this conversation only. The purpose pattern (see [Structure by purpose](#structure-by-purpose) below) is selected automatically based on your request.

![A finished set of slides](/img/guide/slides.png)

## Confirming the structure {#items-in-the-structure-check}

- Slide titles and their order
- **How will you use this?**: **For presenting** (with narration) or **For sharing** (handing out the slides only)

You don't choose the design on the structure card. It depends on the project's theme and template, or on your request.

## Structure by purpose

The purpose of the presentation is identified from your request, and that purpose's flow and checks are applied automatically.

| Purpose | Words in the request | Flow |
|---|---|---|
| Review defense | thesis review, defense, interim review | question → method → results → limits → next plans |
| Research or paper talk | paper talk, lab seminar, journal club, conference talk | paper → problem → method (the paper's figures and tables) → results → limits → discussion questions |
| Class project presentation | class presentation, group project, final presentation | course and team → question → research → analysis → conclusion → references |
| Investor deck | fundraising, IR deck, pitch deck, series A | problem → solution → market → model → traction → competition → team → financials → ask |
| Results report | quarterly results, KPI, against target | key numbers → against target → trend (charts from the material's values) → causes → next plans |
| Project retrospective | project results, completion report, retrospective, post-mortem | goals and period → outcome → against goals → went well, went badly → lessons → follow-ups |
| Product or service pitch | product or solution introduction, sales deck, customer meeting | customer's problem → features and benefits → how it works → cases → how to start |
| Proposal for approval | proposal, grant, business plan, budget request | situation → proposal → evidence → schedule and budget → request |
| Policy or rule change briefing | policy or rule change, information session, effective date | what changes → before and after → who and from when → what to do → contact |
| Training or onboarding | onboarding, internal training, workshop | goals → concepts → step by step → common mistakes → check questions |
| Lecture | lecture, class slides, week n | topic → concepts with examples → summary → next session or assignment |
| Options to recommendation | options review, recommendation, board report | recommendation → situation → options compared → criteria → risks → ask |
| Meeting deck | meeting slides, agenda, briefing, status update | what to decide today → agenda → progress → blockers → owners and dates |

- Each purpose has details to confirm before writing. For example, a results report asks for the period and targets if they aren't in the source, and leaves bracketed blanks if you don't answer.
- Results reports, research talks, project retrospectives and meeting decks use only the material you provide. They search the web only if your request includes words such as "search" or "latest".
- If two purposes match, the one higher in the table is used. The progress steps show "Structure: …" along with the other match.
- If you attach a PowerPoint form, the design follows the form and the flow follows the purpose.

## Setting the number of slides

| Example input | What it does |
|---|---|
| "6 slides", "a 20-slide deck" | Writes the number of slides you set. The maximum is 50. |
| "a 20-minute presentation" | Calculates the minimum number of slides at one slide per two minutes. 20 minutes gives at least 10 slides. If it's under 4 minutes, the time isn't used and 5 to 12 slides are written. |
| Not specified | Writes 5 to 12 slides, depending on the topic. |

If there are more than 6 slides, a table of contents is added as the second slide.

## Slide types

The model chooses the slide type that suits the content: cover, table of contents, item list, table (comparison), metrics (key figures), chart (if the source has figures), diagram (flow and structure) and closing. You can name a type in your request, such as "use a table for the comparison" or "include a flow chart". Diagrams are drawn as shapes that you can edit in the PowerPoint file. Slides whose titles describe a structure, relationship or flow ("Overall structure", "Object relationships", "Request flow") get a diagram even if you don't ask for one. Relationships are drawn as lines labeled with each relation, not as arrows in sequence. After the slides are done, ask "turn slide 4 into a structure diagram" to change that slide to a diagram. In slides written in English, diagram labels and captions are in English too.

## Design {#look}

If the project or agent has a [design brief](../personal/projects.md#design-brief), its colors and fonts are used. If there's a PowerPoint form, its layouts and theme are used.

## Revising

If you ask for something like "make slide 2 more concise", only that slide is rewritten. Requests that change the structure, such as "extend it to 20 slides" or "add a case study slide", are written right away with the new structure, without questions or approval. For details, see [Revising by request](revise). To edit text yourself, reorder slides or download the `.pptx`, use the [PowerPoint editor](pptx).

## Web slides

Web slides under Files › **Working documents** open in the right panel. Edit them with the [Artifact editor](editor).

- Use the **Appearance** menu on the toolbar to change the appearance and accent color, and **Regenerate this slide** in the ⋯ menu to create the selected slide again.
- **Present** starts full-screen presentation mode. Move between slides with `←` and `→`, and exit with `Esc`. You can use a timer (click it to reset to zero), speaker notes (press `N`) and a slide list.
- Under **Download**, choose PowerPoint (PPTX), PDF (for presenting) or text (with notes). If any slides may be cut off or need an evidence check, or if there are unresolved review notes, you're told before exporting.
