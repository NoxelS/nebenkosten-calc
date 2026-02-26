.PHONY: install
install: ## Install the virtual environment and install the pre-commit hooks
	@echo "🚀 Creating virtual environment using uv"
	@uv sync
	@uv run pre-commit install

.PHONY: check
check: ## Run code quality tools.
	@echo "🚀 Checking lock file consistency with 'pyproject.toml'"
	@uv lock --locked
	@echo "🚀 Linting code: Running pre-commit"
	@uv run pre-commit run -a
	@echo "🚀 Static type checking: Running ty"
	@uv run ty check

.PHONY: audit
audit: ## Run security and dependency audits (bandit + pip-audit)
	@echo "🚀 Security audit: Running bandit"
	@uv run bandit -r nebenkosten_calc -c pyproject.toml
	@echo "🚀 Dependency vulnerability scan: Running pip-audit"
	@uv run pip-audit

.PHONY: test
test: ## Test the code with pytest
	@echo "🚀 Testing code: Running pytest"
	@uv run python -m pytest --doctest-modules

.PHONY: test-coverage
test-coverage: ## Run tests with coverage and generate HTML report
	@echo "🚀 Testing with coverage report"
	@echo "⚠️  Coverage report requires codecov to be enabled"

.PHONY: test-parallel
test-parallel: ## Run tests in parallel for faster execution
	@echo "🚀 Running tests in parallel with pytest-xdist"
	@uv run python -m pytest -n auto

.PHONY: test-integration
test-integration: ## Run integration tests only
	@echo "🚀 Running integration tests"
	@uv run python -m pytest tests/integration/ -v

.PHONY: test-property
test-property: ## Run property-based tests with Hypothesis
	@echo "🚀 Running property-based tests with Hypothesis"
	@uv run python -m pytest tests/test_properties.py -v

.PHONY: test-mutation
test-mutation: ## Run mutation tests with mutmut
	@echo "🚀 Running mutation tests with mutmut"
	@uv run mutmut run
	@uv run mutmut results


.PHONY: calc
calc: ## Run the Nebenkosten calculator
	@uv run nebenkosten-calc

.PHONY: build
build: clean-build ## Build wheel file
	@echo "🚀 Creating wheel file"
	@uvx --from build pyproject-build --installer uv

.PHONY: clean-build
clean-build: ## Clean build artifacts
	@echo "🚀 Removing build artifacts"
	@uv run python -c "import shutil; import os; shutil.rmtree('dist') if os.path.exists('dist') else None"

.PHONY: claude-info
claude-info: ## Show information about Claude Code integration
	@echo "📚 Claude Code Integration for nebenkosten-calc"
	@echo ""
	@echo "This project includes .claude/ memory structure for Claude Code."
	@echo "Key files:"
	@echo "  • .claude/CLAUDE.md - Project overview"
	@echo "  • .claude/rules/code-style.md - Coding conventions"
	@echo "  • .claude/rules/testing.md - Test patterns"
	@echo "  • .claude/rules/best-practices.md - Quality standards"
	@echo "  • .claude/rules/deployment.md - CI/CD workflows"
	@echo ""
	@echo "In Claude Code, these files are automatically loaded and provide"
	@echo "context for helping you write, test, and maintain code."
	@echo ""
	@echo "Learn more: @.claude/rules/skills.md"


.PHONY: help
help:
	@uv run python -c "import re; \
	[[print(f'\033[36m{m[0]:<20}\033[0m {m[1]}') for m in re.findall(r'^([a-zA-Z_-]+):.*?## (.*)$$', open(makefile).read(), re.M)] for makefile in ('$(MAKEFILE_LIST)').strip().split()]"

.DEFAULT_GOAL := help
