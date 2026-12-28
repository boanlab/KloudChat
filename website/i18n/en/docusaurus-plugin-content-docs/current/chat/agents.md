---
title: Agents and skills
---

# Agents and skills

An agent is an assistant with a role, instructions, tools and sources already set up. Create your own for work you do often, such as English conversation practice, meeting minutes or paper reviews, or add one a colleague has shared.

For examples of what to enter in each field, see [Agent examples](agent-examples).

![The agent selection menu](/img/guide/at-menu.png)

## Starting a conversation with an agent

To start a new conversation with an agent, select it under **+** → **Agents** in the composer, or select **Run** in the agent list.

For work such as minutes or a bullet-style briefing, use an **official skill**. On the report screen, select **+** → **Skills** → **Meeting minutes** in the composer, attach or paste a transcript or notes, and send "Organize this as meeting minutes". For work you do often, create your own agent with that skill applied ([Working with skills and building agents](skill-recipes)).

When you turn an agent conversation into a report or slides, a menu opens where you select the format. Reports are created in HWP or Word, and slides in PowerPoint.

- The first screen of the conversation shows the agent's **How to use** text and up to six **Conversation starters**. Select one to send it as is.
- An agent conversation uses the model, tools and sources set for the agent. If the agent has sources, the model searches them with the **Search knowledge** tool. The full sources aren't sent with every request.
- Within the same project, other conversations can refer to the conclusions the agent saved as **shared notes**.

There are no built-in agents. Work such as Regulations and procedures, Bullet-style briefing, Compare and decide, Data extraction and totals, and Minutes is handled by official skills.

## Creating an agent

Go to **Customize** → **Agents** → **Add** → **Create agent**, or select **Create agent** at the end of the **+** → **Agents** list in the composer.

![The agent list](/img/guide/agents.png)

The screen has, in order:

1. **Name**, **One-line description** and **Instructions** (the role and rules the agent always follows). To apply instructions to one screen only, write them below a line with `[채팅에서]` (chat), `[보고서에서]` (report) or `[슬라이드에서]` (slides). Text above these lines applies to every screen.
2. **How it works**: Answer directly · Start from a base process · Custom (advanced). See "How it works" below.
3. **Extra work**: the bundles to run (see "Bundles"). With Custom, you build steps instead.
4. **Detailed settings**: shown only for agents that write reports (see "Detailed settings and your templates").
5. **Missing-information questions**: what to ask before writing when the sources don't say. With "Ask for missing information first" on, up to four are asked at a time. * marks a required field.
6. Under **More settings**: **Format & design**, **Conversation start screen**, **Sources**, **Skills and tools**, **Advanced** and **Share** (see "Format, design and sources"). Under **Skills and tools** › **Skills**, set each skill to **Always** or **When needed** (see "An agent's skills").

A new agent is saved only when you select **Create**. Its instructions apply to every conversation, so include only what it should always follow. An agent works when you ask in a conversation. It never runs by itself on a schedule, such as weekly, or re-summarizes its sources.

Use the toggle to pause an agent. Deleting an agent also deletes its sources, index and custom process. Past conversations are kept. The overview on the agent's detail screen shows how it works, and **View details** shows the selected bundles.

## How it works

Select one of three options under **How it works** on the Create agent screen. The agent and its process are saved together. If there's a problem with the process, the agent isn't created and what you entered stays on the screen.

- **Answer directly**: Answers the request right away. An agent that answers in chat doesn't create files (DOCX, HWPX, PDF).
- **Start from a base process**: Follows the steps of a built-in process (Bullet-style briefing, Minutes, Compare and decide and others). If no base process is available to select, this option is shown only for agents that already started from one. For a new agent, you can get the same result with **Answer directly** plus skills set to **Always** and bundles. To get a file, set **Advanced** › Opening screen to **Report** and select **Export to a file after writing** under Finish.
- **Custom (advanced)**: Build your own order from questions, calculations, checks, reviews, other agents and exports. It starts with one step, "This agent". Under **What this agent makes**, select **Report (document)** or **Chat (answer)**. Export steps work only with Report (document). If you add an export step to Chat (answer), a warning appears with a button that switches to Report (document). You can undo this from the notification. Custom processes aren't available for presentations.

## Condition steps and run records

Add a **Condition** step to a custom process to continue along only one branch, depending on the results of earlier steps. Steps are connected by lines, and a condition step has one line for each branch.

- **Rule**: Compares a value from an earlier step (is greater than · equals · is empty · contains). No model is called. The branches are **Yes** and **No**. The values depend on the step: a request (attachments, attachment types, request text), an agent (result type, sections written, length, result text), a calculation (result), a check (issues found, issues not fixed), a review (review comments, issues fixed, unresolved comments), questions (missing items, answers received) and outline approval (outline sections).
- **AI judgment**: The judge model uses your question to select one of 2–4 branches and records the reason in the run history. Internal-only conversations use internal models only. The tokens count toward that request's credits.
- **If there's no value**: The rule goes to **No**. If the AI judgment can't decide, the last branch is used. The run history shows why.
- **Checks before saving**: You can't save if there's a connection back to an earlier step (a loop), a branch with nothing after it, a step that isn't connected to the first step, a condition with empty required fields, or a step other than a condition that connects to more than one next step. The last agent in every branch must produce the same type of output (a document or an answer), and you can't place a condition step between a question and the agent that follows it. Bundles can't contain conditions.
- **Run history**: For each run, you can see the status, input and output of each step and the branch selected. Steps on other branches show as skipped. Only the person who ran it can see it.

## Pipeline canvas

If your agent uses a custom process, you can open its steps as a diagram with **Edit in pipeline canvas** on its detail screen (or **Edit on the canvas** under the custom process). The tabs are **Edit** · **Runs** · **List view**, and changes in either view are saved to the same process.

- **Add steps**: Select an item on the left to add it after the selected step, or drag it onto the canvas. To connect steps, draw a line from the connection point on the right of a step to the next step, or use **Next step** in the side panel (this also works with the keyboard). Only a condition step can connect to more than one next step. The step connected to **Request** is saved as the first step. Items that can't be saved after the selected step, such as an export after a chat agent or a question with no agent after it, are shown with a dashed outline along with the reason and how to fix it.
- **Skills**: Drop a skill on the canvas to open a draft agent with that skill. When you save it, the new agent is added as a step. The chips under an agent are its skills (filled = always, dashed = when needed). Use the side panel to edit the name, instructions, model and how each skill applies.
- **Issues to check**: Steps with a problem found before saving are marked with "!", and a notice appears at the top.
- **Runs**: Shows the last 30 runs with their number (#N), status and the beginning of the request, plus the status (Done · Waiting · Failed · Skipped), input, processing and output of each step. Select **Refresh** to reload.
- A process with branches is read-only in the list view and on the agent screen. Edit it on the canvas. On a phone, select **Add step** below the canvas to open the list of steps.

## Bundles

A bundle is a group of tasks done before and after writing. Select bundles under **Extra work** on the Create agent screen, and use **Details** to turn their items on or off.

| Bundle | Items |
|---|---|
| Prepare before writing | Ask for missing information first · Calculate dates in advance · Calculate amounts and totals in advance |
| Review after writing | Check everything against the sources (Accept only numbers calculated by tools · Also verify job titles and product names) · Format checks · Fix errors and check again |
| Finish | Remove clichés · Export to a file after writing (DOCX, PDF, HWPX or MD) |

- **Getting a file**: When you select **Finish**, a separate **Export to a file after writing** checkbox appears below it. Select it and choose a file format (HWPX by default for official letters, DOCX for others). In base processes, Finish is selected and export is off. Export works only in processes that write a document.
- On the report screen, calculations, format checks and fixing errors are part of writing, so they're marked "Always included". The chat screen has no format checks or export.
- Base processes use the same bundles. Minutes, for example, has all three, with export off. The **Meeting minutes** skill and the **Minutes** document format include the same checks.

## Creating and sharing bundles

- **My bundles**: Create one under **Customize** → **Agents** → **Add** → **Create bundle**, or with **Save this order as a bundle** in a custom process. They appear under Extra work for all your agents. Edit and share them under **Manage bundles**.
- Sharing works the same way as for skills (Only me · Your organization). A bundle or custom process that exports files, has another model review the work or calls another agent applies to others only after an administrator approves it under **Process review**. Agents that use only base processes and built-in bundles are shared right away.

## Format, design and sources {#format--design-and-sources}

These are under **More settings** on the Create agent screen.

- **Format & design**: Set **Default form files** (PowerPoint, Word, Hangul and Excel forms) and a **Design brief** (colors, fonts, table style and density, in your own words). Documents follow the form file if there is one, and the design brief if not. A form attached to the conversation takes priority, then the agent's, then the project's. For agents that write reports with Answer directly or Custom, there's also a **Document format** field. With **Based on the request**, the format is selected for each request. Select one to fix the header fields, section rules and questions for missing details.
- **Conversation start screen**: **How to use** (shown on the first screen of a conversation) and **Conversation starters** (one per line, up to six).
- **Sources**: The files and web addresses the agent searches and cites (**Attach file**, **Add URL**). They aren't sent in full. The agent searches for what it needs. A URL is saved as it was when you added it, and later changes aren't picked up. Sources aren't read again or re-summarized on a schedule, and an agent never runs by itself at set times. It works when you open a conversation and ask.
- **Skills and tools** and **Advanced** (screens, opening screen, model, output language, web search default, variety, color, use memory). If you add a screen before choosing an opening screen, that screen becomes the opening screen. So does setting a skill that works only in reports or slides (such as Meeting minutes) to **Always**. The screens where each skill works are shown below the skills.
- **Share**: Select **Only me** or **Your organization**. When you share with your organization, select **Allow copying and editing** or **Allow copying · contents hidden**.

## Output language, web search and memory

These are under **Advanced** on the Create agent screen.

- **Output language**: Select **Auto (language of the request)**, 한국어, English, 日本語 or 中文, or type a language under **Enter a language**. All answers, reports and slides are then written in that language, whatever the language of the question or sources. If a message asks for another language ("in Korean"), that answer uses the requested language. The setting also applies to shared chatbots.
- **Web search default**: Sets whether web search in the composer starts as **Auto**, **Always** or **Off** in a new conversation with this agent. You can change it for each message in the composer. With **Off**, questions about current facts aren't searched first, but asking it to "search for it" still works. API requests that don't include a web search setting use this value.
- **Use memory**: When this is off, your memories aren't used in this agent's conversations, and those conversations don't create automatic memories or shared notes.

## Detailed settings and your templates {#detailed-settings-and-templates-i-made}

For an agent that writes reports, turn on **Customize for this agent** under **Detailed settings**, below How it works, to change the settings of its document format. You start from the format's own values. When this is off, the format's calculations, checks and structure are used as they are.

- **Calculations before writing**: Select built-in calculations such as dates, quote totals, staffing, total cost per option, must-haves and weighted scores, and career periods. You can also set the **Date basis** (the date in the sources or the day of the meeting).
- **Writing options**: No web search, add images only when asked, fixed outline.
- **Structure rules**: Outline (in order), required tables (column names), lines in the summary at the top, bullet-point style and page limit. These are checked in code.
- **Review rules**: Rules you write in your own words. After writing, a judge model points out sentences that don't follow them. Nothing is changed automatically.
- **Calculation checks**, **AI-judged checks**, **Value corrections**, **Fill in missing content**: Select the built-in checks and correction steps to add.
- **When sources disagree**: If you leave this blank, the text states which value was used and why.

Under **Customize** › **Agents**, **Your templates** lists the document templates you made. **Move to an agent** copies a template's document format, questions, checks and process into a new agent, and the template is kept. For anything new, create an agent from the start and set the document's design with a form file or the design brief under **Format & design**.

## An agent's skills

**Skills and tools** › **Skills** lists the skills the agent uses. Choose how each one applies.

- **Always**: Added to the instructions for every request in every conversation with this agent, the same way as a skill you select in the composer. If a skill is in both places, it's applied once. You can add up to six, about 8,000 tokens in total. If a skill is later edited and the total goes over the limit, skills are applied in order and the ones that don't fit are left out of that request.
- **When needed**: Not added to every request. On the Chat screen, a model that supports tools reads the skill's description and uses it when needed. Skills that work only in reports or slides, such as Meeting minutes, always apply on those screens even when set to **When needed**.
- Each skill has **Preview content** and an approximate token count. The **Always** total is also shown.
- **Use defaults**: All your skills are available when needed, and you can select any skill in the composer. Add only the skills you always want to use and set them to **Always**.
- **Set manually**: Only the skills in the list are used, and only these can be selected in the composer. If the list is empty, the agent doesn't use any skills.
- **+ Add skill (including the store)**: Lists your skills and those in the store (official skills and skills colleagues have shared). Select **Install and add** on a store skill to copy it to your skills and add it to the list.

## Creating an agent from a skill {#make-an-agent-from-a-skill}

Select **Create an agent with this skill** on a skill's detail screen, or the agent button on a skill card, to open the Create agent screen with the details filled in. Check the name and select **Create**.

- The name and one-line description come from the skill, and the instructions from its description and when to use it. The skill's content is added to every request as an **Always** skill, so it isn't copied into the instructions.
- The skill is set to **Always**. The screens follow those of the skill, and the tools follow its required tools (**Use defaults** if it has none).
- A skill from the store is installed in your skills when you select **Create**. If it's already installed, your existing copy is used.

## Saving a conversation as an agent {#save-as-agent}

You can turn a good conversation into an agent. Select **Save as agent** in the **⋯** menu of an artifact card or of the report or slides panel to open the Create agent screen with the details filled in. Nothing is created until you select **Save**.

- The **Instructions** are filled in with what you decided in the conversation (the reader, the length, what to always include and so on). Only your own messages are read, by the model the conversation used. Internal-only conversations are summarized only by internal models, and nothing is sent outside. The other fields are filled in first, and the instructions are added when the summary is ready. If the summary fails, a notice with a **Retry** button appears at the top.
- The conversation's skills, base process and bundles are filled in, and you can choose whether to save the conversation's files as **Sources**.
- Instructions of an agent shared with its contents hidden aren't copied.

## Workspace store

Under **Customize** → **Agents** → **Explore**, **Shared agents** shows the agents other users have shared and the agents [shared with your organization as chatbots](bots.md), with their owners' names. An **Official** badge marks an item shared by an administrator. Select **Add** to create a **copy** in your own list.

- A copy doesn't include the original author's knowledge files. The process and bundles are copied too. If a custom process is still awaiting approval, the copy uses the base process instead.
- You can't edit a copy of an agent shared with its contents hidden, and any change to the original also applies to the copy.
- Other copies are managed independently, so changes to the original don't affect them.

## Skills

A skill is a way of working that you apply to a conversation. Select up to three under **+** → **Skills** in the composer, and they stay on until the conversation ends. Select a skill again to turn it off. Skills you haven't selected can also be used when needed (see "Skills used when needed"). When you select an **official skill**, it's added to your skills and applied right away. A skill includes its own document format, checks and questions.

![The Skills screen](/img/guide/skills.png)

## Managing skills

- Under **Customize** → **Skills**, you can install skills, stop using them, or create your own with a name, description, when to use it, steps, required tools and sharing scope. Under **Automatic checks and scripts**, you can also set the **Checks to run**, **Web search** and **Image**, and **Missing-information questions**. A shared skill is listed in the store, and others add a copy of it.
- **Customize › Skills › Add › Upload skill** accepts a SKILL.md (.md) or a .zip or .skill file that contains one. You can upload several files at once. A .md file needs YAML front matter with `name` and `description`. The .md and .txt files under `resources/` are added to the end of the body as references. Before you upload, you see a preview and the security check results (blocked or warning) for each file. Python scripts under `scripts/` are stored with the skill and run only in the code execution sandbox. Other scripts (.sh, .js and so on) are left out. Others can copy a shared skill with scripts only after an administrator approves it under **Skill review**. The automatic checks can't find every risk. **Upload as draft** saves the skill turned off.
- Use **⋯ → Export (SKILL.md)** on a skill's detail screen to download your skill as a SKILL.md file. You can't share a skill that contains text that looks like a key or token, or invisible direction-control characters.
- A skill that requires tools works only on the Chat screen, with a model that supports tool calling and with the tool connected. If a condition isn't met, the reason is shown.
- Skills you select with **Choose skills** on a project's **Skills** tab appear first in that project's composer.

## Skills used when needed

Skills you haven't selected can also be used. On the Chat screen, a model that supports tools reads the descriptions of your skills and uses the ones a request needs. It considers up to twelve active skills, including copies you installed from the store, and leaves out those already applied to the request. In a conversation with an agent set to **Set manually**, only the skills in its list are considered. To use a skill for every request, select it in the composer or set it to **Always** in an agent.

Python scripts in a skill (the `scripts/` folder of an uploaded skill) are stored with it. When you use the skill in chat, the model runs them with the skill script tool. Scripts run only in the code execution sandbox, never directly on the server.

## Tool skills in reports and slides {#tool-skills-on-reports-and-slides}

Some skills that need tools can also be selected on the Report and Slides screens. These are skills that calculate or check automatically before and after writing, such as **Calculation and unit check** and **Date calculation**. The picker shows "Runs calculations and checks automatically before and after writing". Other skills that need tools can be selected only on the Chat screen.

## Built-in skills

Built-in skills are skills an administrator account created and shared with everyone. They appear under **Customize** › **Skills** › **Explore** as **Created by: Official**. Select **Add** to put a copy in your list. Copies are labeled **Original: Official**, and copies you've edited are labeled **Edited by me · Original: Official**. Unedited copies get the administrator's new versions, and edited copies stay as they are. The checks that agents and document formats use (grounding check, asking for missing details and so on) run even if you don't add the skills.

The lists show the eleven work skills under [Official skills](skill-recipes#official-skills), plus **Grounding check**, **Ask for missing details**, **Calculation and unit check**, **Date calculation**, **Spreadsheet cleanup**, **PDF table → Excel** and **Mask personal data**.

- **Spreadsheet cleanup** removes title, blank, total and note rows and records what it changed on a change log sheet. Rows whose values are all identical aren't deleted, only marked 「중복 의심」 (suspected duplicate). To delete them, ask for the duplicate rows to be deleted.
- **PDF table → Excel** reads only PDFs with selectable text. It can't read scanned PDFs (images).
- Other skills (copy editing, proofreading, removing clichés and so on) aren't shown in the lists, the store or the picker. They still run in bundles (such as removing clichés under Finish) and in conversations that already used them, and you can select them by name in the editors. Administrators can see them with **Show hidden**.
