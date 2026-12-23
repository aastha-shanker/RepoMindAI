# RepoMind AI

**Understand any GitHub codebase before you start changing it.**

RepoMind AI is an AI-powered codebase intelligence tool that analyzes GitHub repositories and turns their source code into an explorable knowledge base. It helps developers understand unfamiliar projects, find relevant code, trace dependencies, and ask questions about how a repository works.

## What it does

- **Repository analysis** — inspects a GitHub repository and its structure.
- **Code search** — finds relevant code using semantic search.
- **Ask your codebase** — ask natural-language questions and get answers grounded in repository code.
- **Dependency exploration** — understand imports and relationships between files.
- **Code intelligence** — inspect symbols, references, and changes across indexed snapshots.

## How it works

Provide a public GitHub repository URL. RepoMind retrieves and processes the repository, creates code chunks and embeddings, and stores the resulting index. Search and question-answering use that index to retrieve relevant code context and generate focused responses.

## Built with

**Frontend:** React, Vite  
**Backend:** Python, FastAPI  
**AI:** Google Gemini (embeddings and language model)  
**Database:** Neon (PostgreSQL)

## Project status

RepoMind AI is under active development. Some analysis results depend on the repository's supported languages and the quality of the available source code.

---

Built to make unfamiliar codebases easier to understand.
