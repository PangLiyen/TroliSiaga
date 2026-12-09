# Design system

For staff reading at arm's length and tapping in a hurry. Tokens are in
[`app/static/style.css`](../app/static/style.css).

## Principles
1. **One obvious next action.** The main button on a page is large, filled and full width.
2. **Exceptions first.** What agrees with MOR is folded away; what needs a person is open.
3. **A symbol and a word, never colour alone.**
4. **Nothing off to the side.** No page, table or menu scrolls horizontally.
5. **Say what is not known:** "not read", "stale", "simulated", "not yet measured".

## Tokens

| Use | Colour | With |
|---|---|---|
| Main action, current page | `#0a5c59` | white text |
| Stop: expired, short, stalled | `#7a0f08` on `#fde3e0` | ✖ |
| Attention: at risk, stale, needs review | `#4d3200` on `#ffe9a8` | ▲ |
| Good: ok, ready | `#0a4a2b` on `#d5f0e1` | ✔ |
| Seeded demo data | `#3d2470` on `#ece6f8` | the word "simulated" |
| Text, secondary text | `#0f1b20`, `#40515a` | |
| Keyboard focus | `#1d4ed8`, 3 px outline | |

Type: the device's own font, 17 px base. Targets: at least 48 px high. Spacing: 4, 8, 12, 16 px.

## Components
Page header, status tag, summary number, location card, task card, table that turns into
blocks when narrow, notice, sticky message, folded section.

## WCAG 2.2, level AA: what was done

| Criterion | How |
|---|---|
| 1.3.1 Info and relationships | Landmarks, table headers, labelled controls |
| 1.4.1 Use of colour | Every status has a word, and a symbol where coloured |
| 1.4.3, 1.4.11 Contrast | Text 4.5:1 or more; control edges 3:1 or more |
| 1.4.10 Reflow | No horizontal scroll at 320 px |
| 2.4.1 Bypass blocks | "Skip to content" link |
| 2.4.7 Focus visible | Outline on every control; focus kept when a page redraws |
| 2.5.8 Target size | 48 px, above the 24 px minimum |
| 4.1.3 Status messages | Announced; errors as alerts |

`make e2e` checks horizontal scroll, control names, target size and text contrast on all six
pages at 320, 390 and 1280 px.

**This is not a conformance claim.** No screen reader test, full audit or test with clinical
staff has been done. A hospital would need all three before relying on it.
