# Project: Rawko - Autonomous AI Agent

## Important: Command Execution
All commands in this project must be prefixed with `devenv shell --` to use the correct Python environment.

Examples:
- `devenv shell -- python main.py`
- `devenv shell -- uv pip install package-name`
- `devenv shell -- pytest tests/`

## Project Overview
Rawko is an autonomous AI agent with multi-LLM evaluation built using Claude Code SDK. It features:
- State machine-driven CLI with Textual TUI
- Multi-LLM consensus (Claude, Gemini, GPT-5) before execution
- Semantic code search using Gemini embeddings and Qdrant
- Event-driven architecture with cancelable operations
- Persistent memory via SQLite and markdown files

## Architecture
- **State Machine**: IDLE → PLANNING → EVALUATING → SYNTHESIZING → PRESENTING → AWAITING_APPROVAL
- **Event Bus**: Process-local event system for all state transitions
- **Memory**: AGENTS.md for context, SQLite for history
- **Indexing**: Gemini embeddings + Qdrant for semantic code search

## Development Guidelines
- Use pure, immutable functions where possible
- Write behavior tests, not implementation tests
- Never mock in tests
- Always handle async cancellation properly
- Read-only tools during PLANNING phase for safety
