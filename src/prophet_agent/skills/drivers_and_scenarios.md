name: drivers_and_scenarios
title: Outside drivers, benchmarks and scenarios in a forecast
summary: Test whether a factor helps, compare official and market views, weigh event risks with probabilities.
aliases: drivers-and-scenarios

# Outside drivers, benchmarks and scenarios in a forecast

A factor enters a forecast in one of three ways. Say which one applies to each factor that matters.

1. **A tested driver.** Fetch the series that measures it, align it to the target's dates, save it as a covariate (`ps.save_series(target, covariates={'peer': values})`) and score it with control_lab `with_covariates` or driver_scan. A past-only driver has the history's length; one known ahead also covers the horizon. Keep it only when it wins on held-out windows. A driver that made no difference is worth reporting. A correlation over the whole history is not a test.
2. **A scenario.** An event the history cannot show, such as a policy decision, an election, a conflict or a supply shock. Give it a trigger, a date, a size and a probability, and apply it with scenario_forecast. The weighted range is then the delivered range.
3. **A stated risk.** Everything else that could matter, with what would show that it is happening.

**Probabilities.** Use a market's price where a liquid market prices that event over that period: prediction_markets, a rate tracker, futures, outright odds. Otherwise use a model with a track record, such as recession_probability. Otherwise use your own judgement, starting from how often such events have happened, then why this case differs. Set `probability_source` to match, and cite it. A thin market is a hint, not a price. Scenarios are branches of one future, so together they add up to at most 1 and the base case is the rest.

**Sizes.** Take the size of an effect from a source that states it, a past episode in the data, or a model result. Give the unit and when it lands. If none exists, give the direction and say the size is unknown.

**Benchmarks.** Put the forecast beside the official projection, the market-implied path or the consensus when one exists. If yours differs, say by how much and why. Agreement is not proof: they often share the same information.

**The newest level.** When a value was published after the series ends (a decision, a release), start the forecast from it and say where it came from.

**Recording.** driver_map action record keeps each finding with its evidence and draws the driver chart: `family` (any factor, in your own words), `signal`, `kind`, `direction`, `effect`, `evidence`, and where you have them `lens`, `magnitude`, `magnitude_kind`, `lag`, `counter` and `trigger`. Set `magnitude_kind` to `'level'` when the figure is a current observed value of the driver (a tonnage, a balance, a rate now), not how far the driver pushes the target; `'effect'` when it is the push on the target. driver_map action plan offers a catalogue of ideas for common targets. It is a prompt for your thinking, not a list to complete.
