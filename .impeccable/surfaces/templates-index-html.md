---
version: 1
slug: "templates-index-html"
primary_target: "templates/index.html"
related_targets: []
---

# Dashboard (templates/index.html)

Scope: the single page of HoYoLab Code Notifier. Mode: Operate. Audience: the owner checking a self-hosted instance from desktop and phone. Task: confirm the checker runs, route games to webhooks, look up sent codes, glance at stats, keep support links present. Constraints: vanilla HTML/CSS/JS in one Flask template, all existing endpoints and behaviors kept.

## Direction contract

THESIS: Codes already end up in a game's in-game mailbox, so the dashboard is that mailbox: every sent code is a letter, filed by game, opened to read. It refuses the category default of a grid of equal neutral cards with icon tiles.

OWN-WORLD: Night-navy ground (#141a2b to #1b2338) with cream letter stock (#ece5d8) for opened content, warm gold hairline trim (#d3bc8e) as the only ornament, muted slate (#4a5366) for inactive. Rounded game-menu sans, codes in a mono. Letters have a folded-corner stamp, game tabs are a tab rail with counts, toggles are reward-slot squares lit in gold when on.

STORY: The owner opens the page, reads the status ribbon (running, interval), scans the mail tabs for new letters, opens one to copy or redeem, then adjusts which recipients get which game.

FIRST VIEWPORT: Top ribbon: name, live status, Check now. Left 60%: mailbox with game tab rail (icons, counts) and the letter list, newest first; selected letter opens on cream stock to its right (desktop) or inline (phone). Right column: Recipients (webhooks) with four game slots each, Add recipient at the foot.

FORM: In-game mailbox, my grounded rank 1 (pick card), seed key 85890477.

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance
