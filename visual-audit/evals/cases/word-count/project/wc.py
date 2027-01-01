"""Count words in a file, or in standard input."""
import sys

text = open(sys.argv[1]).read() if len(sys.argv) > 1 else sys.stdin.read()
print(len(text.split()))
