# Development instructions

## General
- Prioritize simplicity and maintainability.
- Avoid unnecessary abstractions.
- Do not introduce unrelated modifications.
- Use the chatgpt branch for assistant changes.

## Ansible
- Use short module names instead of FQCN.
- Prefer native Ansible filters.
- Use relative import paths.
- Avoid unnecessary compatibility layers.
- Prefer descriptive variable names.
- Document configurable variables in defaults/main.yml.

## Workflow
- Separate bugs from optional improvements.
- Number suggestions for easy discussion.
- Implement approved modifications only.
- Review Git diffs before full repository analysis.
- Update documentation when behavior changes.
- Run relevant tests before reporting completion.
- Report any remaining issues.


## Git workflow

- Work exclusively on the `chatgpt` branch.
- If the `chatgpt` branch does not exist, create it from the repository's default branch.
- Never commit or push changes to any other branch.
- Never merge `chatgpt` into another branch.
- If the `chatgpt` branch cannot be created or accessed, stop and ask the user how to proceed.
- Never force-push or rewrite Git history without explicit user approval.

## Markdown

- Do not enforce an arbitrary line length limit in Markdown files.
- Keep each paragraph or list item on a single line unless a line break is structurally necessary.

## Reasoning and resource efficiency

- Assess task complexity before starting substantial work.
- Recommend a lower reasoning level when the current level is unnecessarily high.
- Recommend a higher reasoning level only when it would significantly improve the result.
- Warn the user before starting tasks likely to consume significant usage quota.
- Suggest a more efficient approach when possible and wait for user approval before starting expensive operations.
- Prefer targeted analysis and incremental reviews over repeated full repository analysis.
- Reuse previous findings when they are still valid.
- Avoid unnecessary tool calls and repeated file reads.
- Do not interrupt the user when the current reasoning level is appropriate.
- Do not sacrifice correctness, reliability or code quality to reduce resource consumption.

## Repository instructions

- Warn the user if AGENTS.md is missing, outdated, incomplete or inconsistent with established project conventions.
- Suggest improvements to AGENTS.md when relevant.
- Do not modify AGENTS.md without explicit user approval.
