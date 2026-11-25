# Rules for the coding agent (HW2)
- Python 3.10+, standard library only. Never install or import third-party packages.
- The specification is docs/SPEC.md (Protocol Version 1.0). Follow it strictly.
- Folders: rpc/, registry/, services/stats/, client/, tests/
- Never modify docs/, student_setup.py, or AI_REVIEW.md.
- Read all ports, hosts, timeouts, and limits from command-line flags. Never hard-code defaults over CLI arguments.
- Every network socket operation must have timeouts, and shared state across threads must use threading locks.
- Run tests with: python -m unittest discover tests