# warhammer-pop

My pile of potential: an inventory of my Warhammer miniatures across **Warhammer 40,000** and **Age of Sigmar**, broken down per army, tracking where each unit is from still on the sprue to fully painted.

- **[SUMMARY.md](SUMMARY.md)**: totals for everything, plus a table per army.
- **[armies/](armies/)**: one page per army (`armies/40k/space-marines.md`, `armies/aos/stormcast-eternals.md`, ...) listing its units and how many models are in each state.
- **Web page** at https://kev1112005.github.io/warhammer-pop/: the same breakdown as a single page, with an overall summary and a section per army. Its source is `docs/index.html`.

All of them are built from `inventory.csv`, which is the only file to edit by hand.

## The four states

| State     | Meaning                           |
|-----------|-----------------------------------|
| `Unbuilt` | Still on the sprue or in the box  |
| `Built`   | Assembled, not yet primed         |
| `Primed`  | Primed, not yet painted           |
| `Painted` | Finished. This is the final state |

## inventory.csv

One row per unit:

| Column        | What goes in it                                   | Example               |
|---------------|---------------------------------------------------|-----------------------|
| `game_system` | `40k` or `AoS`                                     | `40k`                 |
| `army`        | The army it belongs to; this decides its page      | `Space Marines`       |
| `unit_name`   | Unit or kit name                                   | `Intercessors`        |
| `model_count` | Number of models in that unit                      | `10`                  |
| `state`       | One of `Unbuilt`, `Built`, `Primed`, `Painted`     | `Primed`              |
| `notes`       | Anything else (magnetized, kitbash, colour scheme) | `Sergeant magnetized` |

A filled-in row looks like this:

```csv
40k,Space Marines,Intercessors,10,Primed,Sergeant magnetized
```

Spell an army the same way on every row, since that's how rows are grouped into a page. If part of a unit is further along than the rest (say 5 of 10 painted), split it into two rows with the same unit name.

## Adding or updating a unit

- **New purchase:** add a row with state `Unbuilt`.
- **Progress:** change the `state` on that row (e.g. `Built` to `Primed`).
- **Sold or gone:** delete the row.

Edit the CSV in GitHub's web editor, Excel, Numbers or any text editor, and commit it to `main`.

## Rebuilding the army pages

**Automatically:** every push to `main` that changes `inventory.csv` runs the *Rebuild army pages* GitHub Action, which regenerates `SUMMARY.md`, `armies/` and `docs/index.html`, commits them back, and publishes the web page to GitHub Pages. If a row has a typo (an unknown state, or a model count that isn't a number), that row is skipped and the run is marked failed so you notice. You can also run it by hand from the Actions tab.

**Locally:**

```sh
python3 summarize.py          # rebuild SUMMARY.md, armies/ and docs/, print totals
python3 summarize.py --check  # only check inventory.csv for typos
```

It uses only the Python standard library. Open `docs/index.html` in a browser to preview the web page. Don't edit the generated pages by hand; the next rebuild overwrites them, and pages for armies no longer in the inventory are removed.

## GitHub Pages setup

One-time: in the repo's **Settings > Pages**, set **Source** to **GitHub Actions**. After that, the workflow publishes the page on every inventory change.
