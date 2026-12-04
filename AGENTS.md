# Repository guidelines

## Code and examples

- Prioritize clarity. Keep the code didactic and use the simplest implementation that meets the demo's needs. Add abstractions only when they make the example easier to understand.
- This repository uses OCI Locus to teach how to use OCI Generative AI Sandboxes in agents built with OCI Locus. Keep the relevant Locus APIs and sandbox operations easy to find and follow in the examples.

## Python headers and docstrings

- Every Python file must have a module docstring before imports or executable code, using the following four-line header. Keep the author and license fields, set the date to the latest modification in `YYYY-MM-DD` format, and describe the file's purpose.

  ```python
  """
  Author: L. Saetta
  Date last modified: 2026-10-12
  License: MIT
  Description: Demonstrate how an OCI Locus agent uses an OCI sandbox.
  """
  ```

- Whenever you modify a Python file, update its header in the same change. Set `Date last modified` to the date of the change and review `Description` against the updated code. Revise the description if the file's purpose or behavior has changed.
- Every Python function and method must have a Google-style docstring. Start with a short summary and add `Args:`, `Returns:` or `Yields:`, and `Raises:` sections where applicable.

## Python quality checks

- Before declaring a Python change complete, run Black, Pylint and the offline tests from the repository root in the project environment. Include any changed Python files in subdirectories. Fix any issues they report and rerun all three until they pass.

  ```bash
  python -m black *.py tests/*.py
  python -m pylint *.py tests/*.py
  python -m pytest
  ```

- Write tests with pytest in `tests/`, as plain functions with fixtures from `tests/conftest.py`. Offline tests must not reach OCI or a model provider. Mark a test that uses real OCI resources with `@pytest.mark.live`: it is excluded by default and runs only with `python -m pytest -m live`.
