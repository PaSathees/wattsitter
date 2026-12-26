# ADR-014: One timeline, one front agent, a hybrid context

Status: accepted (built T1 to T5, 2026-12-08)
Date: 2026-12-07
Serves: FR-17, FR-33, NFR-10, NFR-12
Amends: ADR-010

## Context

The four agents each have a page and a chat of their own. The housemate posts notes on Home. The Planner has a Plan page and a chat for each item. The Assistant has Ask. The setup agent has a chat on Devices. So the owner has to know which agent to go to. Worse, each agent forgets what the others saw. On 7 Dec the housemate noted that the LG TV's 06:00 timer missed on 3 days. When the owner then asked Ask "why didn't the TV come on?", the Assistant could not see that note.

Recall (C1, 2026-12-07) gave the Assistant a tool to read what the others posted. That fixes the memory. It does not fix the many doors.

## Options
1. Keep the pages and chats as they are. Add more read tools.
2. One timeline and one front agent. Every agent posts to one scroll, newest last, and there is one message box. The front agent answers and calls the others as tools: setup, plan talk, changes.
3. A full multi-agent framework (LangGraph or similar): agents hand off to each other in a graph, with a supervisor.

## Decision

Option 2, built in slices on one branch.

**The timeline is the shared memory.** It holds the housemate's notes and questions, the week's plan, alerts, chats, drafts and the owner's taps, each with its time and device. Code builds it from the rows that exist today (notices, chat turns, plan items, audit). No new store for history.

**One front agent, "Wattsitter".** It is the Assistant, with the others as tools. A tool call runs the specialist's own loop, prompt, model and evals, and returns its draft. Each specialist keeps its one job from ADR-010. So the owner talks to one voice, and each job is still tested on its own.

**The context is hybrid, like a coding agent's.**
- Code finds the focus: the post replied to, device names and aliases ("LGTV", "the telly"), and the last turn's device.
- Code packs a small core in capped slots: the time, the goal line, the focus device's card, timers, habits, Not now, its open changes in this week's plan (since 2026-12-26, FM-16), and its newest timeline lines. Every reading has its time.
- For anything more, the model calls `recall(device, since)` over the timeline, as a coding agent greps a repo.
- The pack is saved in the run's trace. "What I used" under an answer shows it.

**Our own loop stays (ADR-009).** No LangGraph. Hand-offs are tool calls inside one short run. Nothing waits in a graph for the owner (ADR-004).

**Safety does not change.** Maths stays in code. Only the owner's tap writes, through the Actuator.

## Consequences

- One page to learn. The bottom bar is Timeline, Insights, Devices, then Logs and Settings (no more top icons); a desktop sidebar has the first three, Logs and Settings at its foot. Home's charts, Patterns and the Plan are Insights' own three tabs, each with an icon. On a phone the Timeline's filters and Insights' tabs show only icons, the chosen one with its name; the bell ends that row. The month's goal sits under the filters. A chat message wears its speaker's picture, like a post; your side is on the right. The newest plan's changes also open in place in the timeline.
- Old links (/ask, chats) redirect to the timeline, so nothing the phone has saved breaks. "/" opens the timeline; Home is now Insights (/insights). The Plan page stays for its full detail (the month table, Paused, Earlier), as an Insights tab; its Talk posts into the timeline chat. A notice opens the timeline at its post.
- The front agent's prompt grows by one line per specialist tool. Its brief shrinks: the full device list becomes the focus pack plus recall.
- New evals: the right specialist is called, the right context is used, and a missing fact leads to recall.
- A cost: the core pack is about 1,000 tokens a turn. Prompt caching keeps the fixed part at about a tenth of the price.
- Slices: T0 this ADR and a clickable mock. T1 the timeline page from existing rows, with no AI change. T2 one message box on the Assistant, with the context builder and "What I used". T3 setup and plan talk as tools; old chats redirect. Plan talk can also add a change to this week's plan, and plan again now: code picks again with the owner's Not nows and reasons, and the Planner explains. T4 the housemate and the Planner post to the timeline; questions are answered in place. T5 evals, then the three tabs.
