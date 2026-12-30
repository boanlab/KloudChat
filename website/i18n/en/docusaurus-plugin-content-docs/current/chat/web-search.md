---
title: Web search and tools
---

# Web search and tools

Select **+** in the composer and set **Web search** to **Auto**, **Always** or **Off**. The default is **Auto**. If you select **Always** or **Off**, a chip appears in the composer. The setting stays with that conversation, and new conversations start with **Auto**.

![The web search setting in the composer](/img/guide/composer.png)

| Mode | What it does |
|---|---|
| Auto | Searches first if you ask about information that changes over time, such as news, prices, schedules, latest versions, and weather, or that must be exact: phone numbers and hotlines, laws, tax rates, thresholds and benefits, fees, rates and limits, event dates, whether a product or service is available, organizations, and statistics. Legal, tax, financial and health advice is searched first too. Otherwise, it searches only when the model decides it's needed. |
| Always | Always searches for that request. |
| Off | Doesn't search unless you ask for it explicitly, with wording such as "search the web" or "look up". |

When a search runs, the answer shows numbers such as `[n]` and a list of sources. Each request runs up to three searches and reads up to six pages. Weather uses a dedicated tool instead of search. With an internal-only model, the administrator's policy decides whether you're shown the search terms and asked to confirm before they're sent (the default), whether they're sent without asking, or whether web search is turned off. The content of your files is never sent.

In Auto mode, the model doesn't search first for writing, translation and proofreading, code and spreadsheet formulas, role-play, explanations of concepts, or questions about attached or pasted material. Work based on what you provide, such as a meeting agenda, an email draft, an edit, a translation or a fix to pasted code, isn't searched either, unless you mention something to look up, such as "latest", an exchange rate or the weather. To search every time, select **Always**. Follow-up questions (such as "it's 30 million won I need within a year" after an investment question) are judged in the context of the whole conversation. If you write "don't search" or select **Off**, no search runs.

Requests about current information need a search, such as "Exchange rate trends this quarter" or "Changes in Python 3.14". Calculations, translations, summaries of attached text and code fixes don't. Set the mode to **Off** for these to get faster answers without unnecessary sources.

## Grounding check for legal, tax, financial and health questions

The **Grounding check** applies by default to legal, tax, financial and health questions. If an amount, rate or threshold, a phone number or hotline, a dosage, or a legal consequence such as a penalty or fine isn't in the search results or in what you provided, it's marked **(확인 필요)** ("needs checking") in the text. If there are many marks, they're listed together at the end of the answer instead. Guidance such as what to do, which documents to prepare and when to see a professional is kept as written. The result of the check appears in the processing steps, for example as **근거 확인(법률)** ("evidence check (legal)").

## Tools the model uses

Models that support tool calling (marked 🔧 in the list) use the following tools as needed. You can see which tools were used in the processing steps.

| Tool | What it does |
|---|---|
| Web search · Page reading · Weather | Searches the web and reads the text of the pages it needs. |
| Code execution | Runs calculations, table processing and chart generation with real code. This is accurate for arithmetic on large numbers. |
| Arithmetic check | Calculates arithmetic and powers exactly, and compares the result with answer choices or a submitted answer. It works without connecting a separate server, and is used first for requests that need a calculation. |
| Search knowledge | Searches inside attached files and agent sources. |
| Artifacts · Chart creation | Creates the result as a document or chart in the right panel. |
| Save to memory | Saves conclusions to project memory for other conversations in the same project. |
| Connections | External tools that you installed. [Connections](connectors) |

If the administrator hasn't connected a search server or a code execution server, those tools aren't available.
