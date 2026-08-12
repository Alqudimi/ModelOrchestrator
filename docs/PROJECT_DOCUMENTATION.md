# Project documentation

## Overview

ModelOrchestrator is a small Python orchestration project with `engine.py`, `main.py`, utility modules, a UI module, and tests. It is organized as a lightweight application rather than a packaged distribution.

## Development

Create a Python virtual environment, install the dependencies declared by the repository, and start the application through `main.py`. Run the tests in `tests/` before changing orchestration behavior.

## Extension points

Keep model selection, execution, UI concerns, and shared utilities separated. Document each provider adapter, input/output contract, timeout behavior, and failure-retry policy when adding integrations.
