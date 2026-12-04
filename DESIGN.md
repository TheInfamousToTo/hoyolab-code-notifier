---
name: HoYoLab Code Notifier
description: A night-navy in-game mailbox where every sent redemption code is a letter, filed by game.
colors:
  night: "#121726"
  night-2: "#1a2133"
  night-3: "#222a40"
  night-4: "#2b3450"
  trim: "#d3bc8e"
  trim-hover: "#e0cba0"
  trim-soft: "rgba(211, 188, 142, 0.24)"
  trim-faint: "rgba(211, 188, 142, 0.12)"
  letter-trim: "#c9b17f"
  letter-fold: "#d8ccb4"
  cream: "#ece5d8"
  cream-2: "#f5f0e6"
  ink: "#2a3045"
  ink-2: "#5a5f6e"
  ink-deep: "#1b2338"
  text: "#ece5d8"
  text-2: "#b9b2a3"
  text-3: "#9a9486"
  slate: "#4a5366"
  danger: "#e88a7c"
  danger-ink: "#a4392b"
  warn: "#e8bd6a"
  ok: "#8fd18a"
  genshin: "#5fc9d0"
  starrail: "#a98ef0"
  zenless: "#f2b134"
  planet: "#7fcf6c"
typography:
  headline:
    fontFamily: "'M PLUS Rounded 1c', system-ui, -apple-system, 'Segoe UI', sans-serif"
    fontSize: "1.3rem"
    fontWeight: 800
    letterSpacing: "0.01em"
  title:
    fontFamily: "'M PLUS Rounded 1c', system-ui, -apple-system, 'Segoe UI', sans-serif"
    fontSize: "1.15rem"
    fontWeight: 800
    lineHeight: 1.2
    letterSpacing: "0.01em"
  body:
    fontFamily: "'M PLUS Rounded 1c', system-ui, -apple-system, 'Segoe UI', sans-serif"
    fontSize: "15px"
    fontWeight: 400
    lineHeight: 1.5
    fontFeature: "tnum"
  label:
    fontFamily: "'M PLUS Rounded 1c', system-ui, -apple-system, 'Segoe UI', sans-serif"
    fontSize: "0.78rem"
    fontWeight: 400
  button:
    fontFamily: "'M PLUS Rounded 1c', system-ui, -apple-system, 'Segoe UI', sans-serif"
    fontSize: "0.9rem"
    fontWeight: 700
  code-display:
    fontFamily: "'JetBrains Mono', ui-monospace, 'Cascadia Mono', Consolas, monospace"
    fontSize: "clamp(1.2rem, 2.4vw, 1.6rem)"
    fontWeight: 700
    letterSpacing: "0.04em"
  code:
    fontFamily: "'JetBrains Mono', ui-monospace, 'Cascadia Mono', Consolas, monospace"
    fontSize: "0.86rem"
    fontWeight: 500
    letterSpacing: "0.02em"
  figure:
    fontFamily: "'JetBrains Mono', ui-monospace, 'Cascadia Mono', Consolas, monospace"
    fontSize: "1.35rem"
    fontWeight: 700
rounded:
  sm: "8px"
  md: "10px"
  lg: "14px"
  pill: "999px"
spacing:
  xs: "4px"
  sm: "8px"
  md: "12px"
  lg: "16px"
  panel: "18px"
  gutter: "20px"
components:
  panel:
    backgroundColor: "{colors.night-2}"
    textColor: "{colors.text}"
    rounded: "{rounded.lg}"
    padding: "16px 18px 18px"
  button:
    backgroundColor: "{colors.night-3}"
    textColor: "{colors.text}"
    typography: "{typography.button}"
    rounded: "{rounded.pill}"
    padding: "0 16px"
    height: "44px"
  button-hover:
    backgroundColor: "{colors.night-4}"
  button-gold:
    backgroundColor: "{colors.trim}"
    textColor: "{colors.night}"
    typography: "{typography.button}"
    rounded: "{rounded.pill}"
    padding: "0 16px"
    height: "44px"
  button-gold-hover:
    backgroundColor: "{colors.trim-hover}"
  button-danger:
    backgroundColor: "transparent"
    textColor: "{colors.danger}"
    rounded: "{rounded.pill}"
    padding: "0 16px"
    height: "44px"
  button-ink:
    backgroundColor: "{colors.ink}"
    textColor: "{colors.cream}"
    rounded: "{rounded.pill}"
    padding: "0 16px"
    height: "44px"
  icon-button:
    backgroundColor: "transparent"
    textColor: "{colors.text-2}"
    rounded: "50%"
    size: "44px"
  tab:
    backgroundColor: "transparent"
    textColor: "{colors.text-2}"
    rounded: "{rounded.pill}"
    padding: "0 14px 0 6px"
    height: "44px"
  tab-selected:
    backgroundColor: "{colors.cream}"
    textColor: "{colors.ink}"
  letter-row:
    backgroundColor: "transparent"
    textColor: "{colors.text}"
    typography: "{typography.code}"
    padding: "8px 10px"
    height: "52px"
  letter-row-selected:
    backgroundColor: "{colors.night-3}"
  letter:
    backgroundColor: "{colors.cream}"
    textColor: "{colors.ink}"
    rounded: "{rounded.md}"
    padding: "22px 22px 20px"
  slot:
    backgroundColor: "{colors.night-2}"
    textColor: "{colors.text-3}"
    rounded: "{rounded.md}"
    padding: "8px 4px 6px"
    height: "44px"
  slot-on:
    textColor: "{colors.text}"
  input:
    backgroundColor: "{colors.night}"
    textColor: "{colors.text}"
    rounded: "{rounded.md}"
    padding: "0 12px"
    height: "44px"
  dialog:
    backgroundColor: "{colors.night-2}"
    textColor: "{colors.text}"
    rounded: "{rounded.lg}"
    width: "min(520px, calc(100vw - 24px))"
  toast:
    backgroundColor: "{colors.cream}"
    textColor: "{colors.ink}"
    rounded: "{rounded.pill}"
    padding: "12px 18px"
---

# Design System: HoYoLab Code Notifier

## Overview

**Creative North Star: "The In-Game Mailbox"**

The dashboard is the mailbox a HoYoverse player already knows. Sent codes are letters filed by game, and opening one lays it out on cream letter stock. The rest of the page sits on a night-navy ground in three close tonal steps. A warm gold hairline is the only ornament, and its brighter gold marks whatever is lit, selected or primary. Type is a rounded game-menu sans, and every code, count and figure is set in a monospace.

The page is dense and quick to read. It is an operator's page for the owner's own instance, so panels sit close together on 20px gutters, rows are 52px and controls are 44px. Depth comes from tonal steps and hairline borders. Only the opened letter, the ribbon, the dialogs and the toast get a soft drop shadow. Motion is short and eased: letters unfold, dialogs rise 8px and toasts slide up. All motion stops under reduced-motion.

The direction refuses the usual dashboard grid of equal neutral cards with icon tiles. Panels differ in role and weight, and the mailbox holds the most space.

**Key Characteristics:**
- Night-navy tonal ground (`night` to `night-4`), with no pure black and no grey.
- Gold trim (`trim`) as the single accent: hairlines, selected states, the primary button, focus rings.
- Cream stock (`cream`) only for opened or chosen things: the opened letter, the selected tab, the toast.
- Rounded sans for words, mono for codes and numbers, tabular figures throughout.
- Pills for actions and tabs, and 10-14px soft rectangles for surfaces.
- Every touch target is at least 44px.

## Colors

The palette is night navy and warm parchment: one gold accent, one cream stock, and game hues kept to data marks.

### Primary
- **Mailroom Gold** (`trim`): primary buttons (Check now, Save, Send), selected envelope, unread dots, lit reward slots, focus outlines, link color, the trim-rule diamond, select chevrons and the chart line. At 24% (`trim-soft`) it borders the ribbon, dialogs and hovered controls. At 12% (`trim-faint`) it draws panel borders and row dividers. **Lifted Gold** (`trim-hover`) is the hover color for primary buttons only.

### Secondary
- **Letter Stock** (`cream`): opened-letter paper, selected tab, toast background. **Fresh Stock** (`cream-2`) is the code well inside the letter, the hover on letter buttons, and the code text of unread rows.
- **Stock Trim** (`letter-trim`): the gold that reads on cream. It draws the letter's double inner border, dashed code well, avatar ring, letter-button borders and chart tooltip border. **Fold Shade** (`letter-fold`) is used only on the folded corner.
- **Letter Ink** (`ink`) and **Faded Ink** (`ink-2`): text on cream, plus the ink button inside a letter. **Deep Ink** (`ink-deep`) is the code inside the letter and the ink-button hover.

### Tertiary
- **Game hues** (`genshin`, `starrail`, `zenless`, `planet`): small 8px dots in the Archive ledger, one per game. They are never used as surfaces, borders or button colors.
- **Status hues**: `ok` (running dot, with a pulse), `danger` (stopped dot, danger button, critical expiry on dark), `danger-ink` (critical expiry and error toast mark on cream), `warn` (expiring-soon text).

### Neutral
- **Night** (`night`): the page ground under a faint gold radial wash at the top right, and also the input wells and dialog checkbox tiles.
- **Night Panel** (`night-2`): the panels, ribbon, dialogs and unlit slots.
- **Night Raised** (`night-3`): buttons, the hovered and selected letter row, envelope chips, count badges and support links.
- **Night High** (`night-4`): button hover, support-link hover, scrollbar thumb.
- **Parchment Text** (`text`, the same value as `cream`), **Worn Text** (`text-2`) for secondary copy and unselected tabs, **Faint Text** (`text-3`) for counts, hints, dates and ledger labels.
- **Slate** (`slate`): the idle status dot before the first status response.

### Named Rules
**The One Gold Rule.** Gold is the only accent. A new emphasis uses gold at full, soft (24%) or faint (12%) strength. Do not add a new hue for it.

**The Cream Is Opened Rule.** Cream marks something opened or chosen: the opened letter, the active tab, the toast. Panels, rows and inputs stay on night.

**The Hues Are Data Rule.** Game hues appear only as small data marks. The official game icons are what identify each game.

## Typography

**Display Font:** M PLUS Rounded 1c (self-hosted 400/500/700/800, falling back to system-ui)
**Body Font:** M PLUS Rounded 1c
**Label/Mono Font:** JetBrains Mono (self-hosted 500-700, falling back to ui-monospace, Cascadia Mono, Consolas)

**Character:** The rounded sans reads like a game menu, warm and soft-cornered, at 800 for headings. The mono gives codes the look of something to type in exactly.

### Hierarchy
- **Headline** (800, 1.3rem, +0.01em): panel titles (Mail, Recipients, Settings, Archive) and dialog titles.
- **Title** (800, 1.15rem, 1.2): the app name in the ribbon. The sender line in the opened letter uses 800 at 1.05rem.
- **Body** (400, 15px, 1.5, tabular figures): all running copy. Recipient names use 0.95rem, and dialog copy 0.92rem in `text-2`. Empty-state copy is capped at 42ch.
- **Label** (400-500, 0.75-0.82rem): field labels, letter fact terms, ledger terms, hints, counts and expiry dates. Labels are sentence case and never letterspaced caps.
- **Button** (700, 0.88-0.9rem): buttons and tabs. Slot captions use 700 at 0.7rem.
- **Code display** (mono 700, clamp(1.2rem, 2.4vw, 1.6rem), +0.04em): the code in an opened letter, breaking anywhere.
- **Code** (mono 500, 0.86rem, +0.02em): codes in letter rows, set at 700 when unread. Webhook ids (0.72rem) and tab counts (0.75rem) also use mono.
- **Figure** (mono 700, 1.35rem): ledger totals.

### Named Rules
**The Mono Means Exact Rule.** Codes, counts, ids and totals are set in mono, and prose never is.

## Layout

The page is one centered shell, 1240px max with a 20px inset (12px under 720px). A full-width status ribbon at the top holds the seal, name, live status and Check now. Below it the desk grid splits 1.55fr to 1fr (minimum 320px) on 20px gaps. The Mail panel takes the left column. The right column stacks Recipients, Settings (a collapsible details panel) and Support. Archive spans the full width below.

Inside Mail, the letter list and the opened letter sit side by side at 1fr to 1.1fr. The list scrolls within a 460px-minimum well, and the letter sticks 16px from the top. Panels use an 18px inset (14px under 720px), with heads at 16/18/12px.

- **Under 980px:** the desk collapses to a single column.
- **Under 720px:** the ribbon wraps and Check now goes full width. The opened letter moves above the list (`order: -1`) and stops sticking, and the list caps at 360px. Ledger cells form a 2-up grid, and form rows and the dialog game checks stack.
- **Under 480px:** game tabs become a 4-column grid with labels visually hidden (icons and counts stay), and recipient actions drop to their own row.

The spacing rhythm is 4, 8, 12, 16, 18 and 20px. Rows are separated by faint gold hairlines rather than gaps.

## Elevation & Depth

Depth is mostly tonal. Surfaces step from `night` to `night-4`, and edges are gold hairlines at 12% or 24%. Soft, dark, negative-spread drop shadows mark the few things that sit above the desk. There are no hard offset shadows and no glows apart from the running-status pulse.

### Shadow Vocabulary
- **Ribbon** (`box-shadow: 0 8px 24px -12px rgba(0, 0, 0, 0.6)`): the status ribbon.
- **Letter** (`box-shadow: 0 14px 30px -14px rgba(0, 0, 0, 0.7), inset 0 0 0 1px #c9b17f, inset 0 0 0 5px #ece5d8, inset 0 0 0 6px rgba(201, 177, 127, 0.55)`): the opened letter. The lift and the double gold inner border are drawn in one shadow.
- **Dialog** (`box-shadow: 0 30px 60px -20px rgba(0, 0, 0, 0.8)`), over a `rgba(8, 10, 18, 0.7)` backdrop with a 3px blur.
- **Toast** (`box-shadow: 0 12px 30px -10px rgba(0, 0, 0, 0.7)`).
- **Input focus** (`box-shadow: 0 0 0 3px rgba(211, 188, 142, 0.15)`), together with a gold border.
- **Seal** (`box-shadow: inset 0 0 0 3px #1a2133, inset 0 0 0 4px #d3bc8e`): a coin edge on the gold seal.

### Named Rules
**The Paper Lifts Rule.** Panels lie flat on the desk. Only paper (the letter, the toast) and overlays (the ribbon, dialogs) cast a shadow.

## Shapes

Shapes are soft and rounded, like a game menu. Pills (999px) are used for buttons, tabs, tab counts and the toast. Large rounding (14px) is for the ribbon, panels and dialogs. Medium rounding (10px) is for the letter, inputs, reward slots, support links and dashed empty states. Small rounding (8px) is for envelope chips, the code well and skeletons. Avatars, dots, icon buttons and the seal are circles. Icons are inline SVG line icons (stroke 1.8, round caps) at 18px, or 16px inside envelope chips.

The letter keeps one sharp gesture: a 26px folded corner, cut with `clip-path` and shaded by a diagonal fold. Dashed borders always mean a slot to fill or copy: the code well, the UID strip and empty states.

## Components

### Buttons
Buttons are pill-shaped and sturdy, with gold reserved for the action that matters.
- **Shape:** pill (999px), at least 44px high, 16px side padding, 700 weight, icon and label 8px apart.
- **Default:** `night-3` with a `trim-soft` border. On hover it moves to `night-4` with a full `trim` border, and it presses down 1px when active.
- **Gold (primary):** `trim` fill with `night` text, lifting to `trim-hover` on hover. Use one per region: Check now, Save settings, the confirm action in a dialog.
- **Quiet:** a transparent default, for Cancel and exports.
- **Danger:** transparent, with `danger` text and a 35% danger border that fills to 10% on hover. Used for Clear history.
- **On cream:** inside a letter, buttons are transparent with a `letter-trim` border and `ink` text. The ink button (`ink` fill, `cream` text) is the primary there (Copy code).
- **Busy:** 70% opacity, no pointer events, and a spinning icon.
- **Icon button:** a 44px circle, transparent with `text-2` icons. On hover it gets a `night-3` fill and a `trim-soft` border. The danger variant turns `danger` on hover.

### Game tabs
- **Style:** a horizontal rail of pills. Each holds a 32px circular game icon at 75% opacity, the short name, a mono count badge on `night-3`, and a 7px gold new-mail dot when that game has unread letters.
- **Selected:** a `cream` pill with `ink` text, the icon at full opacity, and an inverted count badge (`ink` fill, `cream` text).
- **Mobile:** under 480px the rail becomes a 4-column grid of icon-and-count tabs.

### Letter rows
- **Style:** full-width 52px rows with faint gold hairlines between them. Each row has a 30px envelope chip (8px radius, `night-3`), the code in mono and the expiry in `text-3`.
- **Selected:** a `night-3` row whose envelope chip turns gold with a `night` icon, showing an open envelope.
- **Unread:** an 8px gold dot on the envelope corner, ringed in `night-2`, with the code at 700 in `cream-2`.
- **Expiry:** `warn` when soon, `danger` when critical, struck through when expired.

### Opened letter (signature)
Cream stock (`cream`, 10px radius, 22px padding) with a double gold inner border and a 26px folded corner at the top right. It opens by unfolding (260ms clip-path) and shows the game avatar in a gold ring, "From [Game]", the code in a dashed `cream-2` well, the facts (Expires, Goes to), and the Copy code and Redeem online actions. On desktop it sticks beside the list. On phones it sits above the list.

### Reward slots (recipient routing)
Each recipient row holds four square toggles, one per game, in a 4-column grid with 8px gaps.
- **Off:** `night-2` with a `trim-faint` border, the game icon greyscaled and dimmed to 60%, and the caption in `text-3`.
- **On** (`aria-pressed="true"`): a full `trim` border over a gold top-down wash, a full-color icon, `text` caption and an 8px gold corner dot.
- **Busy:** 60% opacity while the change saves.

### Cards / Containers
- **Corner Style:** 14px (`rounded.lg`).
- **Background:** `night-2`.
- **Shadow Strategy:** none on panels (see Elevation).
- **Border:** 1px `trim-faint`.
- **Internal Padding:** a head at 16px 18px 12px and a body at 0 18px 18px. The panel itself has no padding.
- **Trim rule:** under the head of Mail and Recipients, a 1px gold hairline fades out at both ends with a 7px diamond outlined in gold at its center. This is the system's one ornament.

### Inputs / Fields
- **Style:** `night` well, `trim-faint` border, 10px radius, 44px tall. Labels sit above in `text-2` (0.82rem, 500), and hints sit below in `text-3`.
- **Hover / Focus:** the border goes to `trim-soft` on hover. On focus it becomes `trim` with a 3px gold ring at 15%.
- **Select:** native appearance removed, with a gold chevron drawn in SVG. Options and optgroups sit on `night-2`.
- **Game checks (dialog):** 48px tiles on `night` with a native checkbox colored `trim`. When checked, the tile gets a gold border and an 8% gold fill.

### Dialogs
Native `<dialog>`, up to 520px wide, on `night-2` with a `trim-soft` border and 14px radius. It rises in over 220ms. The head (16px 12px 8px 20px) holds the title and a close icon button. Actions in the body are right-aligned, with Cancel as the quiet button and the confirm as the gold button.

### Toast
A cream pill fixed bottom-center, with `ink` 700 text and an 8px status mark (`ink-2`, success green, or `danger-ink`). It slides up 260ms from below the viewport.

### Ledger (Archive)
A ruled strip of auto-fit cells (minimum 120px) separated by faint gold hairlines. Each cell has a label in `text-3`, with a game-hue dot for game cells, and a mono 700 total. Under 720px it becomes a 2-up grid. The 30-day chart uses a gold line with a gold gradient fill, cream points and a cream tooltip.

### Status ribbon
A `night-2` bar with a 14px radius and `trim-soft` border. It holds a 40px gold seal with a coin edge, the app name, a short tagline, the status (a 9px dot plus text) and the gold Check now button.

## Do's and Don'ts

### Do:
- **Do** make new emphasis from the three gold strengths (`trim`, `trim-soft`, `trim-faint`) on night surfaces.
- **Do** keep cream for opened or selected things, and switch to `letter-trim` and `ink` for borders and text on cream.
- **Do** set every code, count, id and total in JetBrains Mono, with tabular figures.
- **Do** keep every interactive target at least 44px, and give touch controls a visible pressed or selected state rather than relying on hover.
- **Do** show per-game toggles as reward slots with the official game icon: greyscale when off, full color with a gold border and dot when on.
- **Do** separate list rows with faint gold hairlines rather than cards or gaps.
- **Do** stop all animation and transitions under `prefers-reduced-motion`.

### Don't:
- **Don't** lay the page out as a grid of equal neutral cards with icon tiles.
- **Don't** add a second accent hue, or use game hues as fills, borders or button colors.
- **Don't** add ornament beyond the trim rule, the letter's double trim and fold, and the seal.
- **Don't** put a shadow on a panel. Shadows are for paper and overlays.
- **Don't** set prose or labels in mono, or labels in letterspaced uppercase.
- **Don't** use glyph or emoji icons. Icons are inline SVG line icons.
