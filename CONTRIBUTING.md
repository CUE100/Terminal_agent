# Contributing to `at-agent`

Contributions, bug reports, and safety improvements are welcome!

## Local Setup & Testing
```bash
git clone [https://github.com/CUE100/Terminal_agent.git](https://github.com/CUE100/Terminal_agent.git)
cd Terminal_agent
python3 -m unittest discover -p "test_*.py" -v
bash -n install.sh
```

## Guidelines
* Keep read-only vs. destructive command gating strict—never auto-run writes, moves, or deletes.
* Add a unit test in `test_at_agent.py` for any new command, parser rule, or safety check.
* Open an issue before making large architectural changes.
