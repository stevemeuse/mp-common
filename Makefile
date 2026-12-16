# mp-common: shared code and the style guide for the MP series. Nothing here is installed;
# apps vendor the files with `make sync-common` (which runs sync.py).
PYTHON ?= /usr/bin/python3

.PHONY: all test lint clean

all:
	@:

test:
	QT_QPA_PLATFORM=offscreen $(PYTHON) -m unittest discover -s tests -t . -v

lint:
	ruff check .

clean:
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
