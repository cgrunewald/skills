# Review a plan or a technical design before it is carried out

Read it, then the parts of the project it touches. Check:
- Does each step work given the code as it is now? Verify that the files, functions, commands and flags it names exist.
- What is missing: steps, error cases, migration, rollback, tests, a way to tell it worked?
- Which assumption, if wrong, sinks the plan? Is it checked early?
- Do the numbers work out? Recompute capacity, cost, time and size from the figures given.
- What happens when a part fails, runs twice, runs late or runs at the same time as another?
- Does it contradict itself, or its stated goals and limits?
- Is there a clearly simpler way to reach the same goal?
