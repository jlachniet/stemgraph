# Design

Colors come from the dark scales of [Radix Colors](https://www.radix-ui.com/colors). The one exception is the
Build button's hover color, halfway between grass-8 and grass-9: grass-9 itself is too bright a step up.

Icons come from [Radix Icons](https://github.com/radix-ui/icons). SVGs are copied into `assets/icons/`.

## Nodes

Every node type belongs to a category, shown as a 2px strip of its colour along the top of the title bar
(`NODE_CATEGORIES` and `CATEGORY_COLORS` in `theme.py`). Give a new node type one of these. If none fits, you
may propose a new category with its own colour, distinct from the others, but ask the user before adding it.

| Category | Nodes | Colour |
|---|---|---|
| Input | Input | blue-9 |
| Output | Output | grass-9 |
| Separate | MVSEP, Match Stems to Mix, Split Center/Side | purple-9 |
| Line up | Match Dynamics, Match EQ, Match Level, Match Mastering | orange-9 |
| Mix | Mix, Gain, Pan, Invert, Map Channels | pink-8 (pink-9 is too bright beside the others) |

A suboption is a node option that only shows while another option is set a certain way: a checkbox that's checked,
or a dropdown on certain choices. On an MVSEP node, every option of the chosen model is a suboption of Model, since
the model decides which options there are; Category and Model aren't. Indent a suboption's caption and box (or its
checkbox) by one grid cell. The indent is always one cell, however deeply the suboption is nested.

A node with suboptions is one grid cell wider than it would otherwise be, so the indented ones keep the room the
others have.

An MVSEP node's width fits its model instead: wide enough, in whole grid cells, for every row's caption in full and
the longest choice in each of its dropdowns, from 13 cells up to 18. Past 18, long choices are cut short. Its width
changes only when the model does, not as options are chosen.

## Dropdowns

List a dropdown's choices roughly from worst to best: lower to higher sample rate, worse to better resampling,
coarser to finer resolution, a fast search before an exhaustive one. Auto, where there is one, stays first. Choices
that aren't better or worse than each other, like Left and Right, go in their natural order.
