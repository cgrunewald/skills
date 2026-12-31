# Current session, oldest first

## USER #1
add a script that exports my notes db to a csv file

## Assistant
I'll add export.py. The notes table has id, title and body columns.

## USER #2
actually make it json, csv will choke on the newlines. and dont add any dependencies, this has to run on a stock python

## USER #3
oh and have it print how many notes it exported when its done

## Assistant
Done. export.py writes your notes as JSON, uses only the standard library, and prints the number of notes at the end.
