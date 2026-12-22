name: analysis_cells
title: Writing analysis cells
summary: Small cells, carried files, printed results, joins, large files, and answers straight from a file.
aliases: analysis-cells

# Writing analysis cells

- One job per cell. Print what it learned in a few lines, and read the output before the next one.
- Load the sandbox_python contract with load_tools before your first cell. It lists the helpers (`pl`, `ps`, `sc`) with exact names, arguments and returns. `pl` is not polars. Many `ps` helpers return a pair: `value, report = ps.hampel(x)`. Tools such as backtest_series are actions, not imports.
- Every run starts with an empty `out/`. The newest copy of each earlier file is at `in/carried/<name>`. Pass `carry=[{'run_id': ..., 'file': 'out/x.json'}]` for an older one. Read a saved series with `pl.load_series`, not by hand. Extend a ledger with `ps.Ledger.open`; never start it again.
- Give each cell a `name` of one to four words that says what it does.
- When a cell fails, read the last lines of the error and change that one thing. After two similar failures, print the type and a small sample of the object that misbehaved.
- Print what each transformation changed: rows before and after, blanks created, first and last date. For a join, print the matched and unmatched counts, and check that the key is unique on the side you expect. Compare names after `pl.tidy_text`.
- Large files: `pl.size_report(path)` first, then `pl.query("SELECT ... GROUP BY ...", t=path)`. Totals come from the whole file; a sample is for shape only.
- Print every figure the answer will state with `pl.result("name", value, "unit")`, and quote it as printed.
- Several entities: analyse each on its own, save them with `pl.save_panel(series, 'out/series.json')`, and never add them up silently.

Questions answered from a file:
- Compute totals, shares, rankings and changes in a cell. Cite file, sheet and column, and say which rows were left out and why.
- "Is it really slipping?" is a test: `ps.change_test(values, recent=28, dates=dates)`. Quote its reading. A forecast's slope does not show that a change has happened.
- Use `pl.chart` when a picture answers better than a sentence. The title states the finding, bars start at zero, and every entry in its `problems` is fixed.
- Keep a cleaned table that later questions will need with save_table.
