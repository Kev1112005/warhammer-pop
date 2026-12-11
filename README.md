# warhammer-pop

My pile of potential: an inventory of my Warhammer miniatures across **Warhammer 40,000** and **Age of Sigmar**, broken down per army, tracking where each unit is from still on the sprue to fully painted.

- **Web page:** https://kev1112005.github.io/warhammer-pop/ with an overall summary and a section per army.
- **[SUMMARY.md](SUMMARY.md):** the same totals as a table per army.
- **[armies/](armies/):** one page per army, such as `armies/40k/dark-angels.md` or `armies/aos/skaven.md`.

All of these are generated. The only files to edit by hand are `armies.csv` and `inventory.csv`.

## The states

| State     | Meaning                                        |
|-----------|------------------------------------------------|
| `Unbuilt` | Still on the sprue or in the box               |
| `Built`   | Assembled, not yet primed                      |
| `Primed`  | Primed, not yet painted                        |
| `Painted` | Finished. This is the final state              |
| *(blank)* | Not set yet; shown as **Not set**, separately  |

## armies.csv

Every army I collect, one row each, so an army shows up even before any units are logged.

| Column        | What goes in it                                 |
|---------------|-------------------------------------------------|
| `game_system` | `40k`, `AoS`, `Warcry` or `Kill Team`               |
| `army`        | Army name, spelled the same as in inventory.csv |
| `main`        | `yes` for my main army (listed first, marked)   |
| `notes`       | Anything else                                   |
| `owner`       | Optional. Whose models these are if not yours (for example `Kevin's wife`). That army shows on the pages but stays out of the overall totals. |

## inventory.csv

One row per unit (or part of a unit):

| Column        | What goes in it                                                        | Example              |
|---------------|------------------------------------------------------------------------|----------------------|
| `game_system` | `40k`, `AoS`, `Warcry` or `Kill Team`                                    | `AoS`                |
| `army`        | Army it belongs to; this decides its page                               | `Skaven`             |
| `box`         | The box it came from                                                    | `Skaventide`         |
| `spearhead`   | AoS only: the Spearhead it counts toward. Blank means an extra model    | `Gnawfeast Clawpack` |
| `unit_name`   | Unit or kit name                                                        | `Clanrats`           |
| `model_count` | Number of models                                                        | `20`                 |
| `state`       | `Unbuilt`, `Built`, `Primed`, `Painted`, or blank for not set           | `Primed`             |
| `notes`       | Anything else (magnetized, kitbash, colour scheme)                      |                      |
| `also_in`     | Optional. Another army these same models also count toward, written as `game/army` (several separated by `;`). They show on both pages but count once in the overall totals. | `40k/Orks` |

```csv
AoS,Skaven,Skaventide,Gnawfeast Clawpack,Clanrats,20,Primed,Two units of 10
```

On each Age of Sigmar army page, units with a `spearhead` value come first, grouped by Spearhead. Everything else is listed underneath as **Other models (not in a Spearhead)**. That's how the extra models from the Skaventide and Dominion launch boxes are kept apart.

Rows for the same unit in the same state are combined into one line on the pages, whatever box they came from. The Box column then lists every source, for example `Indomitus (Space Marine half) + Extras`. Rows stay separate only when they sit in different sections (a Spearhead and the extras below it).

If part of a unit is further along than the rest (say 5 of 10 painted), split it into two rows with the same unit name.

## Adding or updating a unit

- **New purchase:** add a row (with the army in `armies.csv` if it's a new one), state `Unbuilt` or blank.
- **Progress:** change the `state` on that row (e.g. `Built` to `Primed`).
- **Sold or gone:** delete the row.

Edit the CSVs in GitHub's web editor, Excel, Numbers or any text editor, and commit to `main`.

## Rebuilding

**Automatically:** every push to `main` that changes either CSV runs the *Rebuild army pages* GitHub Action. It regenerates `SUMMARY.md`, `armies/` and `docs/index.html`, commits them back, and publishes the web page to GitHub Pages. If a row has a typo (an unknown state, or a model count that isn't a number), that row is skipped and the run is marked failed so you notice. You can also start it by hand from the Actions tab.

**Locally:**

```sh
python3 summarize.py          # rebuild everything and print totals
python3 summarize.py --check  # only check the CSVs for typos
```

It uses only the Python standard library. Open `docs/index.html` in a browser to preview the web page. Don't edit generated files by hand; the next rebuild overwrites them.

## Sources for box contents

Box contents and Spearhead line-ups were checked against Warhammer Community's Spearhead rules sheets, Warhammer Community and Tale of Painters for Skaventide, Goonhammer for Dominion, and retailer listings for the Spearhead and Vanguard boxes.

## GitHub Pages setup

One-time, already done: in **Settings > Pages**, **Source** is set to **GitHub Actions**.
