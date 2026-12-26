# {Project Name} - Technology Stack

## Languages & Runtimes

| Technology | Version | Purpose |
|------------|---------|---------|
| {Language} | {version} | {Primary/secondary language for what} |
| {Runtime} | {version} | {Server runtime, build tool, etc.} |

## Frameworks

| Framework | Version | Component | Purpose |
|-----------|---------|-----------|---------|
| {Framework} | {version} | {which service/component} | {what it provides} |
| {Framework} | {version} | {component} | {purpose} |

## Key Libraries

### {Component/Service 1}

| Library | Purpose |
|---------|---------|
| {library} | {what it's used for} |
| {library} | {what it's used for} |
| {library} | {what it's used for} |

### {Component/Service 2}

| Library | Purpose |
|---------|---------|
| {library} | {what it's used for} |
| {library} | {what it's used for} |

## Data Stores

| Store | Type | Purpose |
|-------|------|---------|
| {Database} | {RDBMS/NoSQL/etc.} | {Primary data, sessions, cache, etc.} |
| {Queue} | {Message broker} | {Async tasks, events, etc.} |
| {Cache} | {In-memory store} | {Session cache, data cache, etc.} |

## External Services & Integrations

| Service | Protocol | Purpose |
|---------|----------|---------|
| {Service name} | {REST/gRPC/AMQP/etc.} | {What integration provides} |
| {Service name} | {Protocol} | {Purpose} |

## Design Patterns

### Architectural Patterns

- **{Pattern Name}**: {Brief explanation of how it's applied in this project}
- **{Pattern Name}**: {Explanation}

### Code Patterns

- **{Pattern Name}**: {Where and how it's used}
- **{Pattern Name}**: {Explanation}

## Coding Conventions

### File Organization
- {Convention about file naming}
- {Convention about directory structure}
- {Convention about module organization}

### Naming Conventions
- **Files**: {camelCase/PascalCase/snake_case and when}
- **Functions**: {naming pattern, e.g., verbNoun}
- **Classes/Types**: {naming pattern}
- **Constants**: {UPPER_SNAKE_CASE}
- **Database Tables**: {snake_case}

### Code Style
- {Formatting convention}
- {Import organization}
- {Comment style}

### Error Handling
- {How errors are handled}
- {Error response format}
- {Logging conventions}

## Build & Development

### Build Tools
| Tool | Purpose |
|------|---------|
| {Tool} | {What it does} |
| {Tool} | {What it does} |

### Development Commands
```bash
{command}    # {description}
{command}    # {description}
{command}    # {description}
```

### Environment Configuration
| Variable | Purpose | Required |
|----------|---------|----------|
| `{VAR_NAME}` | {What it configures} | Yes/No |
| `{VAR_NAME}` | {What it configures} | Yes/No |

---

## Template Usage Notes

**For the indexer agent:**

1. Discover technologies by reading:
   - `package.json`, `pyproject.toml`, `Cargo.toml`, `go.mod`, etc.
   - Import statements in source files
   - Configuration files
   - Docker/compose files
2. Only include libraries that are architecturally significant
3. Omit dev dependencies unless they affect code patterns (e.g., TypeScript)
4. Design patterns should be derived from actual code analysis
5. Coding conventions should be observed from existing code, not assumed
6. Remove this "Template Usage Notes" section from final output
