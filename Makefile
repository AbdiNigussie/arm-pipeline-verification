
.PHONY: regression full evidence plots reproduce
regression:
	python3 run.py
full:
	python3 run.py --full
	$(MAKE) plots evidence
evidence:
	python3 tools/audit.py
plots:
	python3 tools/plot.py
	python3 tools/trace_lesson.py
.PHONY: xsim
xsim:
	python3 xsim_check.py
reproduce:
	python3 tools/reproduce.py
