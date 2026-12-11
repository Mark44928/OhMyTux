PREFIX ?= /data/data/com.termux/files/usr
BINDIR ?= $(PREFIX)/bin

.PHONY: check install uninstall

check:
	python3 -m py_compile ohmytux.py tests/test_ohmytux.py && echo "compile: OK"
	python3 tests/test_ohmytux.py

install:
	install -m 755 ohmytux.py $(DESTDIR)$(BINDIR)/ohmytux

uninstall:
	rm -f $(DESTDIR)$(BINDIR)/ohmytux
