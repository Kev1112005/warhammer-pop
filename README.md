# warhammer-pop

My pile of potential: an inventory of my Warhammer miniatures across **Warhammer 40,000** and **Age of Sigmar**, tracking where each unit is in the hobby pipeline, from still on the sprue to fully painted.

## The four states

Every unit is in exactly one state:

| State     | Meaning                                  |
|-----------|------------------------------------------|
| `Unbuilt` | Still on the sprue or in the box          |
| `Built`   | Assembled, not yet primed                 |
| `Primed`  | Primed, not yet painted                   |
| `Painted` | Finished. This is the final state         |

## The inventory

Everything lives in [`inventory.csv`](inventory.csv), one row per unit:

| Column        | What goes in it                                   | Example                 |
|---------------|---------------------------------------------------|-------------------------|
| `game_system` | `40k` or `AoS`                                     | `40k`                   |
| `faction`     | Army or faction                                    | `Space Marines`         |
| `unit_name`   | Unit or kit name                                   | `Intercessors`          |
| `model_count` | Number of models in that unit                      | `10`                    |
| `state`       | One of `Unbuilt`, `Built`, `Primed`, `Painted`     | `Primed`                |
| `notes`       | Anything else (magnetized, kitbash, colour scheme) | `Sergeant magnetized`   |

A filled-in row looks like this:

```csv
40k,Space Marines,Intercessors,10,Primed,Sergeant magnetized
```

If part of a unit is further along than the rest (say 5 of 10 painted), split it into two rows with the same name so the counts stay accurate.

## Updating it

- **New purchase:** add a row with state `Unbuilt`.
- **Progress:** change the `state` on that row (e.g. `Built` to `Primed`).
- **Sold or gone:** delete the row.

The CSV opens fine in Excel, Numbers, Google Sheets or any text editor. GitHub also shows it as a searchable table in the browser.

## Summary

To see how many units and models are in each state:

```sh
python3 summarize.py
```

It prints totals per state, overall and per game system. It uses only the Python standard library.
