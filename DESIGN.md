---
name: shelfspace
description: The ad dummy. A newspaper makeup sheet where sold space is blocked in first and editorial flows around it
colors:
  ground: "#e2e2dd"
  sheet: "#f7f7f3"
  ink: "#1b1a17"
  ink-2: "#47443d"
  ink-3: "#5c5951"
  rule: "#c4c4bc"
  pencil: "#275f80"
  pencil-line: "#9cc3d9"
  pencil-wash: "#e3eef4"
  grease: "#b3261e"
  grease-wash: "#f6e1dc"
  focus: "#1d5fd1"
typography:
  mast: { fontFamily: "Libre Franklin", fontSize: "clamp(2.4rem, 5vw, 3.6rem)", fontWeight: 900, letterSpacing: "-0.035em" }
  section: { fontFamily: "Libre Franklin", fontSize: "1.5rem", fontWeight: 800, letterSpacing: "-0.02em" }
  block-title: { fontFamily: "Libre Franklin", fontSize: "1.35rem", fontWeight: 800 }
  body: { fontFamily: "Libre Franklin", fontSize: "16px", fontWeight: 400, lineHeight: 1.5 }
  figure: { fontFamily: "DM Mono", fontSize: "0.9rem", fontWeight: 400, fontFeature: "tnum" }
  stamp: { fontFamily: "Libre Franklin", fontSize: "0.82rem", fontWeight: 700, letterSpacing: "0.08em" }
rounded:
  everything: "0"
spacing:
  side: "clamp(16px, 3vw, 40px)"
  gutter: "20px"
  notes-column: "340px"
components:
  sold-block:
    backgroundColor: "{colors.sheet}"
    textColor: "{colors.ink}"
  stamp:
    textColor: "{colors.grease}"
---

# Design System: shelfspace

## Overview

**Creative North Star: "The ad dummy"**

Before a newspaper page is written, the ad department draws it: a sheet with the column grid in non-photo blue,
sold ads blocked in as boxes crossed corner to corner, labelled with advertiser, size and rate. Editorial copy
fills whatever is left. Sponsored search works the same way, so the demo page is that sheet: sponsored slots are
drawn first as sold blocks, organic results flow into the columns, the auction's reasoning is written in the
margin as makeup notes, and the advertiser ledger underneath is the rate book.

## Colors
- **Ground** is grey newsprint, **sheet** is the dummy paper. No cream.
- **Pencil blue** draws the grid, the cross on sold space and every annotation (rates, notes).
- **Ink** is type and borders. **Grease red** marks only the live item: the ad just clicked, its ledger row and
  its charge stamp. Everything else stays ink (one decoded item at a time).

## Typography
Libre Franklin (newspaper gothic, variable) for everything set in words; DM Mono with tabular figures for every
amount, rate and count, right aligned.

## Layout
Folio line, slug line (search), then the sheet with the margin notes at 340px to its right, then the rate book.
The layout never changes with a search; only the contents do. Under 1000px the notes go below the sheet; under
640px sold blocks stack and the grid shows two columns.

## Motion
One moment: the charge stamp lands (scale and blur settle, 520ms ease-out) and the live ledger bar extends.
Reduced motion: none.

## Do's and Don'ts
- Do show money in exact cents; spend bars on a true linear scale with the even-pace tick.
- Do say why a campaign lost (outranked, sat out for pacing, out of budget, no match) in words.
- Don't round, abbreviate or chart money as a sparkline.
- Don't use red for anything but the live item.
