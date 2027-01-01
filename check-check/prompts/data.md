# Review data, or conclusions drawn from it

If there is a facts file, a script measured it over every row; use it to see the whole file, then open the data to confirm. Read any schema, README or code that says what the data should look like. Check:
- Validity: repeated keys, missing values, mixed formats or units, values that are impossible or far out of line, rows that point to something that does not exist in another file.
- Meaning: do the columns hold what their names and the documentation say? Is anything cut off, shifted or duplicated by a bad export or join?
- Conclusions: recompute every number a report or chart claims from the data. Look for averages of averages, wrong denominators, unlike periods compared, and causes claimed from mere correlation.
- Exposure: personal or secret values that should not be there.

Give the line or key of a real example for each problem, and how many rows it affects. Unusual alone is not wrong. But when a value also fits a known kind of mistake, such as exactly 100 times a normal one, report it as a likely error and say what would confirm it.
