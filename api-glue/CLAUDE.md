# API-Glue repository guide

Build a prompt-driven GitHub → Linear → Discord integration that can recover a failed step and export runnable Python. The repository begins as a documentation pack. Implementation starts only after the documentation check in [the build prompt](CLAUDE_CODE_PROMPT.md).

## Start each session

1. Read [memory](docs/memory.md), [rules](docs/rules.md) and [tasks](docs/tasks.md). Check actual files and version control status. Keep unrelated edits.
2. At first launch, review all eight documents. On later launches, read the relevant design and contracts before modifying code. The product requirements govern scope, the rules govern safety, and implementation describes proposed contracts. Record justified changes in the same session.
3. Take the first incomplete task whose dependencies are met. Run a focused check before marking it done. Keep work moving on independent tasks when an external account is unavailable.
4. Record actual results and the next runnable step in memory. Keep tokens, customer content and full webhook URLs out of all documents and transcripts.

## Navigation

- [Product and success criteria](docs/prd.md)
- [Technology and system boundaries](docs/architecture.md)
- [Safety and engineering conventions](docs/rules.md)
- [Interface and accessibility](docs/design.md)
- [Delivery checklist](docs/tasks.md)
- [Decisions and evidence](docs/memory.md)
- [User journeys and recovery](docs/appflow.md)
- [Contracts, provider documentation and tests](docs/implementation.md)

Do not imply a live provider test, deployment, sponsor integration or successful export without evidence. The suggested commands become real only as their tooling is implemented.
